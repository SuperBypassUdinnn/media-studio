"""Parametric Blender 5.3 Device Rigs and Refractive Glass Shaders.

Purpose:
    Generates Blender Python geometry and Principled BSDF shader snippets for
    non-flacon product rigs (``curved-phone-ui``, ``glass-laptop-slab``, and
    ``refractive-lens-orbs``) with optional UI screen texture binding.

Data & Logic Flow:
    ``preset_geometry`` + optional ``screen_texture_path`` ->
    ``build_device_rig_snippet`` -> Blender Python string embedded into
    ``stage_3d.build_blender_stage_script``.

Key Components:
    - ``DEVICE_RIG_PRESETS``: Supported device/glass preset names.
    - ``build_device_rig_snippet``: Emits Blender mesh, glass (IOR 1.48), and
      ``ShaderNodeTexImage`` node-graph code parented to ``ProductRoot``.
    - ``materialize_scene_layer``: Resolves relative layer paths against
      ``base_dir`` and renders a ``type: "blender_3d"`` still PNG.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

DEVICE_RIG_PRESETS: tuple[str, ...] = (
    "curved-phone-ui",
    "glass-laptop-slab",
    "refractive-lens-orbs",
)


def _glass_shader_block() -> str:
    return """
glass_mat = bpy.data.materials.new("RefractiveGlass148")
glass_mat.use_nodes = True
bsdf_glass = glass_mat.node_tree.nodes.get("Principled BSDF")
if bsdf_glass:
    bsdf_glass.inputs['Base Color'].default_value = (0.98, 0.99, 1.0, 1.0)
    bsdf_glass.inputs['Roughness'].default_value = 0.01
    if 'IOR' in bsdf_glass.inputs:
        bsdf_glass.inputs['IOR'].default_value = 1.48
    if 'Transmission Weight' in bsdf_glass.inputs:
        bsdf_glass.inputs['Transmission Weight'].default_value = 1.0
    elif 'Transmission' in bsdf_glass.inputs:
        bsdf_glass.inputs['Transmission'].default_value = 1.0
    if 'Coat Weight' in bsdf_glass.inputs:
        bsdf_glass.inputs['Coat Weight'].default_value = 0.25
        bsdf_glass.inputs['Coat Roughness'].default_value = 0.01
"""


def _screen_shader_block(screen_texture_path: Path | None) -> str:
    tex_repr = repr(str(screen_texture_path)) if screen_texture_path is not None else "None"
    return f"""
screen_mat = bpy.data.materials.new("DeviceScreenUI")
screen_mat.use_nodes = True
s_nodes = screen_mat.node_tree.nodes
s_links = screen_mat.node_tree.links
bsdf_scr = s_nodes.get("Principled BSDF")
_tex_path = {tex_repr}
if bsdf_scr:
    bsdf_scr.inputs['Base Color'].default_value = (0.01, 0.012, 0.02, 1.0)
    bsdf_scr.inputs['Roughness'].default_value = 0.08
    if 'Specular IOR Level' in bsdf_scr.inputs:
        bsdf_scr.inputs['Specular IOR Level'].default_value = 0.08
    if _tex_path:
        tex_coord = s_nodes.new("ShaderNodeTexCoord")
        tex_node = s_nodes.new("ShaderNodeTexImage")
        tex_node.image = bpy.data.images.load(_tex_path)
        s_links.new(tex_coord.outputs['Generated'], tex_node.inputs['Vector'])
        if 'Emission Color' in bsdf_scr.inputs:
            s_links.new(tex_node.outputs['Color'], bsdf_scr.inputs['Emission Color'])
            bsdf_scr.inputs['Emission Strength'].default_value = 1.6
        else:
            s_links.new(tex_node.outputs['Color'], bsdf_scr.inputs['Base Color'])
    else:
        bsdf_scr.inputs['Base Color'].default_value = (0.03, 0.05, 0.10, 1.0)
        if 'Emission Color' in bsdf_scr.inputs:
            bsdf_scr.inputs['Emission Color'].default_value = (0.12, 0.30, 0.72, 1.0)
            bsdf_scr.inputs['Emission Strength'].default_value = 1.2
"""


def build_device_rig_snippet(
    preset_geometry: str,
    screen_texture_path: Path | None = None,
) -> str:
    """Return a Blender Python snippet building the requested device/glass rig."""
    if preset_geometry not in DEVICE_RIG_PRESETS:
        raise ValueError(f"Unsupported device rig preset: {preset_geometry!r}")

    header = f"""
root_obj = bpy.data.objects.new("ProductRoot", None)
scene.collection.objects.link(root_obj)
root_obj.location = (0, 0, 0)
{_glass_shader_block()}
{_screen_shader_block(screen_texture_path)}
"""

    if preset_geometry == "curved-phone-ui":
        body = """
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.72))
chassis = bpy.context.active_object
chassis.name = "PhoneChassis"
chassis.scale = (0.58, 0.06, 1.18)
chassis.data.materials.append(obs_mat)
bpy.ops.object.shade_smooth()
c_bev = chassis.modifiers.new("Bevel", type='BEVEL')
c_bev.width = 0.055
c_bev.segments = 5
c_sub = chassis.modifiers.new("Subdiv", type='SUBSURF')
c_sub.subdivision_type = 'SIMPLE'
c_sub.levels = 2
c_sub.render_levels = 2
c_bend = chassis.modifiers.new("CurvedEdge", type='SIMPLE_DEFORM')
c_bend.deform_method = 'BEND'
c_bend.deform_axis = 'X'
c_bend.angle = math.radians(12.0)
chassis.parent = root_obj
hero_obj = chassis

bpy.ops.mesh.primitive_plane_add(
    size=1.0, location=(0, -0.032, 0.72), rotation=(math.radians(90.0), 0, 0)
)
screen = bpy.context.active_object
screen.name = "PhoneScreen"
screen.scale = (0.52, 1.10, 1.0)
screen.data.materials.append(screen_mat)
s_sub = screen.modifiers.new("Subdiv", type='SUBSURF')
s_sub.subdivision_type = 'SIMPLE'
s_sub.levels = 3
s_sub.render_levels = 3
s_bend = screen.modifiers.new("CurvedEdge", type='SIMPLE_DEFORM')
s_bend.deform_method = 'BEND'
s_bend.deform_axis = 'X'
s_bend.angle = math.radians(12.0)
screen.parent = root_obj

bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -0.038, 0.72))
glass = bpy.context.active_object
glass.name = "PhoneCoverGlass"
glass.scale = (0.54, 0.006, 1.12)
glass.data.materials.append(glass_mat)
if hasattr(glass, 'visible_shadow'):
    glass.visible_shadow = False
g_sub = glass.modifiers.new("Subdiv", type='SUBSURF')
g_sub.subdivision_type = 'SIMPLE'
g_sub.levels = 3
g_sub.render_levels = 3
g_bend = glass.modifiers.new("CurvedEdge", type='SIMPLE_DEFORM')
g_bend.deform_method = 'BEND'
g_bend.deform_axis = 'X'
g_bend.angle = math.radians(12.0)
glass.parent = root_obj
"""
    elif preset_geometry == "glass-laptop-slab":
        body = """
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -0.18, 0.08))
base = bpy.context.active_object
base.name = "LaptopBaseSlab"
base.scale = (1.35, 0.88, 0.045)
base.data.materials.append(obs_mat)
b_bev = base.modifiers.new("Bevel", type='BEVEL')
b_bev.width = 0.015
b_bev.segments = 4
base.parent = root_obj

bpy.ops.mesh.primitive_cube_add(
    size=1.0, location=(0, 0.252, 0.56), rotation=(math.radians(-16.0), 0, 0)
)
lid = bpy.context.active_object
lid.name = "LaptopLidBack"
lid.scale = (1.36, 0.016, 0.86)
lid.data.materials.append(obs_mat)
l_bev = lid.modifiers.new("Bevel", type='BEVEL')
l_bev.width = 0.015
l_bev.segments = 4
lid.parent = root_obj

bpy.ops.mesh.primitive_plane_add(
    size=1.0, location=(0, 0.24, 0.56), rotation=(math.radians(74.0), 0, 0)
)
screen = bpy.context.active_object
screen.name = "LaptopScreen"
screen.scale = (1.28, 0.78, 1.0)
screen.data.materials.append(screen_mat)
screen.parent = root_obj
hero_obj = screen

bpy.ops.mesh.primitive_cube_add(
    size=1.0, location=(0, 0.232, 0.56), rotation=(math.radians(-16.0), 0, 0)
)
glass = bpy.context.active_object
glass.name = "LaptopGlassPanel"
glass.scale = (1.32, 0.012, 0.82)
glass.data.materials.append(glass_mat)
if hasattr(glass, 'visible_shadow'):
    glass.visible_shadow = False
glass.parent = root_obj
"""
    else:  # refractive-lens-orbs
        body = """
orb_specs = [
    ("RefractiveOrbHero", (0.0, 0.0, 0.65), 0.42),
    ("RefractiveOrbLeft", (-0.68, 0.25, 0.48), 0.24),
    ("RefractiveOrbRight", (0.64, -0.18, 0.82), 0.20),
]
hero_obj = root_obj
for oname, oloc, orad in orb_specs:
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=orad, location=oloc)
    orb = bpy.context.active_object
    orb.name = oname
    bpy.ops.object.shade_smooth()
    orb.data.materials.append(glass_mat)
    orb.parent = root_obj
    if oname == "RefractiveOrbHero":
        hero_obj = orb
"""

    return header + body


def build_flacon_rig_snippet() -> str:
    """Return the default luxury-perfume-flacon Blender Python geometry snippet."""
    return """
root_obj = bpy.data.objects.new("ProductRoot", None)
scene.collection.objects.link(root_obj)
root_obj.location = (0, 0, 0)

# Flacon Body: Dimensions (Width=0.55, Depth=0.30, Height=0.75) centered at z=0.575
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0.575))
bottle = bpy.context.active_object
bottle.name = "HeroBottle"
bottle.scale = (0.55, 0.30, 0.75)
bottle.data.materials.append(obs_mat)
bpy.ops.object.shade_smooth()
bev = bottle.modifiers.new("Bevel", type='BEVEL')
bev.width = 0.035
bev.segments = 5
bottle.parent = root_obj
hero_obj = bottle

# Gold Neck Collar
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.14, depth=0.15, location=(0, 0, 1.025))
collar = bpy.context.active_object
collar.name = "GoldCollar"
collar.data.materials.append(gold_mat)
bpy.ops.object.shade_smooth()
c_bev = collar.modifiers.new("Bevel", type='BEVEL')
c_bev.width = 0.015
c_bev.segments = 3
collar.parent = root_obj

# Obsidian Magnetic Cap
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.18, depth=0.35, location=(0, 0, 1.275))
cap = bpy.context.active_object
cap.name = "CapOnyx"
cap.data.materials.append(obs_mat)
bpy.ops.object.shade_smooth()
cap_bev = cap.modifiers.new("Bevel", type='BEVEL')
cap_bev.width = 0.02
cap_bev.segments = 4
cap.parent = root_obj

# Gold Ring on Cap Base
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.184, depth=0.03, location=(0, 0, 1.115))
cap_ring = bpy.context.active_object
cap_ring.data.materials.append(gold_mat)
cap_ring.parent = root_obj

# Gold Cartouche Plaque on Front (Flush on front face at y = -0.152)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -0.152, 0.575))
plaque = bpy.context.active_object
plaque.name = "GoldPlaque"
plaque.scale = (0.34, 0.005, 0.46)
plaque.data.materials.append(gold_mat)
p_bev = plaque.modifiers.new("Bevel", type='BEVEL')
p_bev.width = 0.01
p_bev.segments = 3
plaque.parent = root_obj

# Engraved 3D Text on Plaque (Parented to root_obj)
font_main = Path("/usr/share/fonts/noto/NotoSerif-Bold.ttf")
font_sub = Path("/usr/share/fonts/liberation/LiberationSerif-Regular.ttf")

bpy.ops.object.text_add(location=(0, -0.156, 0.62))
pq_txt = bpy.context.active_object
pq_txt.data.body = "AURUM NOCTIS"
pq_txt.data.extrude = 0.008
pq_txt.data.align_x = 'CENTER'
pq_txt.data.align_y = 'CENTER'
pq_txt.data.space_character = 1.25
if font_main.is_file():
    pq_txt.data.font = bpy.data.fonts.load(str(font_main))
pq_txt.rotation_euler = (math.radians(90.0), 0.0, 0.0)
pq_txt.scale = (0.045, 0.045, 0.045)
pq_txt.data.materials.append(engraved_mat)
pq_txt.parent = root_obj

bpy.ops.object.text_add(location=(0, -0.156, 0.51))
pq_sub = bpy.context.active_object
pq_sub.data.body = "EXTRAIT DE PARFUM"
pq_sub.data.extrude = 0.005
pq_sub.data.align_x = 'CENTER'
pq_sub.data.align_y = 'CENTER'
pq_sub.data.space_character = 1.45
if font_sub.is_file():
    pq_sub.data.font = bpy.data.fonts.load(str(font_sub))
pq_sub.rotation_euler = (math.radians(90.0), 0.0, 0.0)
pq_sub.scale = (0.022, 0.022, 0.022)
pq_sub.data.materials.append(engraved_mat)
pq_sub.parent = root_obj
"""


def resolve_optional_asset_path(raw: Any, base_dir: Path | None) -> Path | None:
    """Resolve an optional relative asset path against ``base_dir``."""
    if not raw:
        return None
    path = Path(str(raw))
    return path if path.is_absolute() or base_dir is None else (base_dir / path)


def materialize_scene_layer(
    layer: dict[str, Any],
    scratch_dir: Path,
    width: int,
    height: int,
    base_dir: Path | None = None,
    index: int = 0,
    render_fn: Callable[..., Any] | None = None,
) -> Path | None:
    """Render a ``type: "blender_3d"`` EffectCraft scene layer to an RGBA PNG."""
    from media_studio.stage_3d import Stage3DSpec, render_3d_stage_still

    preset = str(layer.get("preset") or "curved-phone-ui")
    if preset not in DEVICE_RIG_PRESETS:
        return None
    spec = Stage3DSpec(
        model_path=resolve_optional_asset_path(layer.get("model_path"), base_dir),
        preset_geometry=preset,
        screen_texture_path=resolve_optional_asset_path(layer.get("screen_texture_path"), base_dir),
        primary_color=str(layer.get("primary_color", "#080B11")),
        accent_color=str(layer.get("accent_color", "#F59E0B")),
        product_rotation_deg=float(layer.get("product_rotation_deg", 0.0)),
    )
    scratch_png = scratch_dir / f"blender3d_{index:02d}.png"
    renderer = render_fn or render_3d_stage_still
    renderer(spec, scratch_png, width=width, height=height)
    return scratch_png


def build_environment_material_block() -> str:
    """Return the non-device studio environment material definitions
    (Dark Slate Pedestal, High-Gloss Dark Marble Floor, Warm Golden Bokeh).

    These are omitted for ``DEVICE_RIG_PRESETS`` so device rigs render with a
    true transparent RGBA background (no opaque floor/pedestal/bokeh objects).
    """
    return """
# Dark Slate Pedestal Material
ped_mat = bpy.data.materials.new("PedestalChrome")
ped_mat.use_nodes = True
bsdf_p = ped_mat.node_tree.nodes.get("Principled BSDF")
if bsdf_p:
    bsdf_p.inputs['Base Color'].default_value = (0.10, 0.12, 0.16, 1.0)
    bsdf_p.inputs['Metallic'].default_value = 0.95
    bsdf_p.inputs['Roughness'].default_value = 0.06

# High-Gloss Dark Marble Floor Material
floor_mat = bpy.data.materials.new("Floor")
floor_mat.use_nodes = True
bsdf_fl = floor_mat.node_tree.nodes.get("Principled BSDF")
if bsdf_fl:
    bsdf_fl.inputs['Base Color'].default_value = (0.010, 0.012, 0.018, 1.0)
    bsdf_fl.inputs['Roughness'].default_value = 0.04
    bsdf_fl.inputs['Metallic'].default_value = 0.2

# Warm Golden Bokeh Lights Material
bokeh_mat = bpy.data.materials.new("WarmBokeh")
bokeh_mat.use_nodes = True
bsdf_bk = bokeh_mat.node_tree.nodes.get("Principled BSDF")
if bsdf_bk:
    bsdf_bk.inputs['Base Color'].default_value = (1.0, 0.65, 0.18, 1.0)
    if 'Emission Color' in bsdf_bk.inputs:
        bsdf_bk.inputs['Emission Color'].default_value = (1.0, 0.65, 0.18, 1.0)
        bsdf_bk.inputs['Emission Strength'].default_value = 5.5
"""
