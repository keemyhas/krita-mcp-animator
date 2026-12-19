"""
shot_scaffold.py - Studio shot/project scaffolding plan (P2).

Pure plan builder (no Qt/Krita): folder structure, overscan canvas math,
stage/version naming, and the exact studio layer hierarchy (00_GUIDES ->
99_WORK) as data. bridge.py executes the plan against live Krita, probing
File Layers / Transform Masks / group pass-through / grayscale conversion
and reporting honest warnings where the Krita Python API cannot comply.

Naming (article Part 2): PROJ_SC##_SH###_STAGE_v###.ext, shots numbered in
tens (SH010, SH020) so inserts (SH015) never renumber the film.
"""

import os

STAGE_CODES = ("LAY", "RGH", "TIE", "CLN", "COL")

PASS_FOLDERS = ["BG_FAR", "BG_MID", "FX_BACK", "CHAR_A_BASE", "CHAR_A_SHAD",
                "CHAR_A_RIM", "FX_FRONT", "FG_PROPS"]


def _layer(name, layer_type, parent, opacity=255, blending="normal",
           inherit_alpha=False, visible=True, color_label=0, probe=None):
    return {
        "name": name, "type": layer_type, "parent": parent,
        "opacity": int(opacity), "blendingMode": blending,
        "inheritAlpha": bool(inherit_alpha), "visible": bool(visible),
        "colorLabel": int(color_label), "probe": probe,
    }


def build_shot_plan(project_root, scene_id="SC01", shot_id="SH010", stage="LAY",
                    version=1, char_id="CHAR_A", delivery_width=1920,
                    delivery_height=1080, overscan_pct=15, fps=24,
                    frame_count=192, dpi=150, ocio_config=""):
    """Build the full scaffold plan dict (pure; no filesystem/Qt effects)."""
    if not project_root:
        raise ValueError("projectRoot is required")
    stage = str(stage).upper()
    if stage not in STAGE_CODES:
        raise ValueError("stage must be one of %s, got %r" % ("/".join(STAGE_CODES), stage))
    if int(frame_count) < 1:
        raise ValueError("frameCount must be >= 1")
    if int(delivery_width) < 16 or int(delivery_height) < 16:
        raise ValueError("delivery size must be >= 16px per side")
    overscan_pct = max(0, int(overscan_pct))

    canvas_w = int(round(int(delivery_width) * (1.0 + overscan_pct / 100.0)))
    canvas_h = int(round(int(delivery_height) * (1.0 + overscan_pct / 100.0)))
    doc_name = "%s_%s_%s_v%03d" % (scene_id, shot_id, stage, int(version))
    shot_dir = os.path.join(str(project_root), "02_SHOTS", "%s_%s" % (scene_id, shot_id))
    kra_path = os.path.join(shot_dir, "01_KRITA", doc_name + ".kra")

    folders = [
        os.path.join(str(project_root), "00_PREPROD", "01_Script_Boards"),
        os.path.join(str(project_root), "00_PREPROD", "02_Animatic"),
        os.path.join(str(project_root), "00_PREPROD", "03_ColorScript"),
        os.path.join(str(project_root), "01_ASSETS", "Characters", str(char_id)),
        os.path.join(str(project_root), "01_ASSETS", "Backgrounds"),
        os.path.join(str(project_root), "01_ASSETS", "Audio", "VO_Master"),
        os.path.join(str(project_root), "01_ASSETS", "Audio", "Shot_Slices"),
        os.path.join(str(project_root), "01_ASSETS", "Audio", "SFX_Music"),
        os.path.join(shot_dir, "01_KRITA"),
        os.path.join(shot_dir, "02_REF"),
        os.path.join(shot_dir, "04_COMP"),
        os.path.join(str(project_root), "03_EDIT_MASTER", "Timeline"),
        os.path.join(str(project_root), "03_EDIT_MASTER", "Exports"),
    ]
    folders += [os.path.join(shot_dir, "03_RENDERS", pf) for pf in PASS_FOLDERS]

    C = str(char_id)
    layers = [
        # 00 guides (never exported; solo-pass visibility excludes them)
        _layer("00_GUIDES_NO_EXPORT", "grouplayer", None),
        _layer("Camera_CropBox", "vectorlayer", "00_GUIDES_NO_EXPORT"),
        _layer("Perspective_Floor_Grid", "paintlayer", "00_GUIDES_NO_EXPORT", opacity=51),
        _layer("ColorScript_Palette_Ref", "paintlayer", "00_GUIDES_NO_EXPORT"),
        # 01 foreground parallax
        _layer("01_FG_ELEMENTS", "grouplayer", None),
        _layer("BG_FG_Plane", "paintlayer", "01_FG_ELEMENTS", probe="filelayer"),
        _layer("Cam_Parallax_FG", "paintlayer", "01_FG_ELEMENTS", probe="transformmask", visible=False),
        # 02 front FX
        _layer("02_FX_FRONT", "grouplayer", None),
        _layer("FX_Sparks_Glow", "paintlayer", "02_FX_FRONT", blending="screen", opacity=220),
        _layer("FX_Smoke_Front", "paintlayer", "02_FX_FRONT"),
        # 03 character (line / lighting / color subgroups; passthrough OFF)
        _layer("03_%s" % C, "grouplayer", None),
        _layer("%s_LINE_GROUP" % C, "grouplayer", "03_%s" % C),
        _layer("Line_Tint", "paintlayer", "%s_LINE_GROUP" % C, inherit_alpha=True),
        _layer("Ink_Face_Mouth", "paintlayer", "%s_LINE_GROUP" % C, probe="grayscale"),
        _layer("Ink_Hair_Secondary", "paintlayer", "%s_LINE_GROUP" % C, probe="grayscale"),
        _layer("Ink_Body_Main", "paintlayer", "%s_LINE_GROUP" % C, probe="grayscale"),
        _layer("%s_LIGHTING_GROUP" % C, "grouplayer", "03_%s" % C),
        _layer("Rim_Light", "paintlayer", "%s_LIGHTING_GROUP" % C,
               blending="screen", inherit_alpha=True),
        _layer("Core_Shadow", "paintlayer", "%s_LIGHTING_GROUP" % C,
               blending="multiply", opacity=140, inherit_alpha=True),
        _layer("Shadow_Mask_Base", "paintlayer", "%s_LIGHTING_GROUP" % C),
        _layer("%s_COLOR_GROUP" % C, "grouplayer", "03_%s" % C),
        _layer("AutoFill_Work", "paintlayer", "%s_COLOR_GROUP" % C, probe="colorizemask"),
        _layer("Flats_Hair_Props", "paintlayer", "%s_COLOR_GROUP" % C),
        _layer("Flats_Body_Base", "paintlayer", "%s_COLOR_GROUP" % C),
        # 04 back FX
        _layer("04_FX_BACK", "grouplayer", None),
        _layer("Contact_Floor_Shadow", "paintlayer", "04_FX_BACK",
               blending="multiply", opacity=128),
        _layer("FX_Dust_Back", "paintlayer", "04_FX_BACK"),
        # 05 midground (focal plane) + transform mask
        _layer("05_BG_MIDGROUND", "grouplayer", None),
        _layer("BG_Mid_Plane", "paintlayer", "05_BG_MIDGROUND", probe="filelayer"),
        _layer("Cam_Parallax_MID", "paintlayer", "05_BG_MIDGROUND", probe="transformmask", visible=False),
        # 06 far sky
        _layer("06_BG_FAR_SKY", "grouplayer", None),
        _layer("BG_Far_Plane", "paintlayer", "06_BG_FAR_SKY", probe="filelayer"),
        _layer("Cam_Parallax_FAR", "paintlayer", "06_BG_FAR_SKY", probe="transformmask", visible=False),
        # 99 work layers (never exported)
        _layer("99_WORK_NO_EXPORT", "grouplayer", None),
        _layer("TieDown_Pass", "paintlayer", "99_WORK_NO_EXPORT", opacity=64, probe="grayscale"),
        _layer("Rough_Secondary_Red", "paintlayer", "99_WORK_NO_EXPORT",
               color_label=8, probe="grayscale"),
        _layer("Rough_Body_Blue", "paintlayer", "99_WORK_NO_EXPORT", color_label=3, probe="grayscale"),
        _layer("Solid_White_Canvas_BG", "paintlayer", "99_WORK_NO_EXPORT", visible=False),
    ]

    animated_layers = [
        spec["name"] for spec in layers
        if spec["type"] == "paintlayer"
        and spec["parent"] not in ("00_GUIDES_NO_EXPORT", "99_WORK_NO_EXPORT")
        and spec["probe"] != "transformmask"
    ]

    return {
        "projectRoot": str(project_root),
        "sceneId": str(scene_id), "shotId": str(shot_id), "stage": stage,
        "version": int(version), "charId": str(char_id),
        "docName": doc_name, "kraPath": kra_path, "shotDir": shot_dir,
        "delivery": {"width": int(delivery_width), "height": int(delivery_height)},
        "canvas": {"width": canvas_w, "height": canvas_h,
                   "overscanPct": overscan_pct, "dpi": int(dpi)},
        "cropBox": {
            "x": (canvas_w - int(delivery_width)) // 2,
            "y": (canvas_h - int(delivery_height)) // 2,
            "width": int(delivery_width), "height": int(delivery_height),
        },
        "fps": int(fps), "frameCount": int(frame_count),
        "folders": folders,
        "layers": layers,
        "animatedLayers": animated_layers,
        "passFolders": list(PASS_FOLDERS),
        "colorManagement": {
            "ocioConfig": str(ocio_config or ""),
            "passBitDepthDefault": 8,
        },
    }
