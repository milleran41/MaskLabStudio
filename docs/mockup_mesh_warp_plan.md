# Mockup Mesh Warp Plan

Date: 2026-08-02

## Core Decision

Do not build separate deformation engines for bottles, cans, fabric, and flags.
Build one shared `MeshWarpEngine`, then expose different user-facing modes on top.

The modes should differ only in controls:

- Bottle: simplified vertical wrap with flexible side edges.
- Can: simplified cylindrical wrap, possibly 6 control points.
- Fabric: visible mesh grid, default 4x4 or 6x6.
- Flag: fabric mesh plus stronger light/shadow blending.
- Free warp: mesh grid plus a push/pull brush.

Internally these should all become a mesh of triangles and UV coordinates.

## Why This Matters

A realistic mockup is not only geometry.

For fabric and flags, geometry alone makes the design follow folds, but the result can
still look like a flat sticker. The original surface lighting must come back on top of
the warped design.

The working model should be:

1. Base photo remains untouched.
2. Shape mask defines where the editable surface exists.
3. Warped design is clipped by that shape mask.
4. Light/shadow maps from the original photo are applied back over the warped design.

## Mockup Template Data

A prepared mockup should save at least:

- `base.png` - original photo;
- `surface-mask.png` - alpha mask of the editable surface;
- `light-map.png` - grayscale lighting/fold map;
- `shadow-map.png` - optional dark folds;
- `highlight-map.png` - optional bright highlights;
- `mesh.json` - control points and grid size;
- `project.json` - template metadata and user settings.

This separates "remove outside background" from "preserve the object's own light,
shadows, folds, and texture".

## Fabric And Flag Controls

Start simple:

- 3x3: very simple deformation;
- 4x4: default manual mode;
- 6x6: folds and more complex surfaces;
- 8x8: precise work, optional later.

Do not start with a 20x20 grid. It is too much for the user and too heavy to render.

Add a later "Push Fabric" tool:

- radius;
- strength;
- softness.

The brush moves the nearest mesh point strongly and nearby points softly, using a smooth
distance falloff.

## Lighting Controls

Expose understandable sliders:

- surface shadows;
- surface highlights;
- fabric/texture strength.

The first simple version can derive maps from the original surface luminance:

- shadow = dark parts of the surface;
- highlight = bright parts of the surface;
- midtone = mostly unchanged.

## First Implementation Path

1. Stabilize current layer and mask behavior.
2. Add a "Prepare Mockup" flow for one surface:
   - select or paint surface mask;
   - generate a light map from the masked area;
   - save the template data.
3. Add a mesh overlay in Mockups:
   - 4x4 grid first;
   - draggable points;
   - low-resolution preview while dragging;
   - full render after mouse release.
4. Add lighting blend over the warped design.
5. Add presets for bottle, can, fabric, and flag as UI modes on top of the same engine.

## Product Rule

The alpha mask should describe the object shape. It should not destroy the object's
internal shadows, highlights, folds, or texture. Those belong to the surface and must be
preserved as reusable mockup data.
