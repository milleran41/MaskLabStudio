# MaskLab Studio Architecture

## Product shape

MaskLab Studio is a hub application. The main window does not perform every operation
itself. It selects a workflow and opens a focused module window.

## Module contract

Every module should eventually accept:

- `input.png` - source image;
- `project.json` - current project state;
- optional `mask.png` - alpha or selection mask;
- optional `settings.json` - module settings.

Every module should return:

- `output.png` - rendered result;
- optional `mask.png` - updated alpha mask;
- optional `project_patch.json` - changes for the main project.

## Image exchange v0

Modules can now pass rendered images to each other through the shared transfer folder:

- `Documents/MaskLabStudio/Transfers`;
- the Background module can send the current composed result to Masks;
- the Background module can send the current composed result to Mockups;
- receiving modules open directly with the transferred image already loaded.

This is the first step before a full `.masklab` project file. It keeps the workflow fast
without forcing the user to manually save and reopen the same image.

## Integration rule

Downloaded open-source projects stay in `MaskLab_research` until we decide:

- the license is safe for a commercial product;
- the dependency size is acceptable;
- the result quality is good enough;
- the engine can run locally without hurting app stability.

## First candidates

- Background: `rembg`, `withoutbg`, `rembg-web`.
- Smart masks: `segment-anything`, `a-person-mask-generator`.
- Mockups and transforms: `fabric.js`, `perspective.js`, `glfx.js`.

## Background module v0

The first implemented module is `Background`.

It keeps the source image untouched and writes a new RGBA result image. It can also
compose the cut object over a replacement background:

- transparent background;
- solid color background;
- image background fitted to the canvas;
- background visibility control;
- first shadow blending pass for softer compositing on new backgrounds.

The module has two engine paths:

- `rembg`: preferred when installed;
- `fast-border`: built-in fallback that samples the image edges and flood-fills similar
  background pixels.

This lets the product shell work immediately while a stronger AI engine is integrated
later as an optional dependency or packaged module.

## Mask module v0

The second implemented module is `Masks`.

It keeps two separate grayscale masks:

- removal mask: areas that will become transparent;
- protect mask: areas the user marked as foreground/object.

The first version supports manual brush editing, restore, undo, zoom, scroll, mask PNG
export, and transparent PNG export. Later, SAM or person segmentation can write into the
same mask data instead of replacing the module.

Saved masks can also be written into the shared user mask library:

- `Documents/MaskLabStudio/Masks`;
- each saved mask gets a PNG and a small JSON metadata file;
- mockup and layer tools use this library as the first shared asset shelf.

## Mockup module v0

The first implemented mockup window is a layer workspace.

It supports:

- loading a base image;
- choosing a mask from the shared mask library;
- adding an image as a new layer;
- fitting the added image into the active mask area;
- layer visibility, deletion, selection, and opacity;
- saving the composed result as PNG.

This is intentionally simple. It creates the working surface for later perspective,
cylindrical deformation, fabric/displacement behavior, and mesh warp.

## Study-only references

- AGPL projects and projects without a clear license stay as UX/architecture references only.
