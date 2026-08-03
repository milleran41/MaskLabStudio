# MaskLab Studio

MaskLab Studio is a new modular direction for image work: background removal, masks,
mockups, export presets, and future deformation tools.

The current `MaskLab` prototype remains untouched. This project starts from a clean
command-center architecture, where every major workflow can open as a separate module.

## First architecture

- Main window: module launcher and status panel.
- Module windows: separate workspaces for background, masks, mockups, export, and research.
- Research references: stored outside the product code and opened from the module panel.
- Workspace folders: each module gets its own temporary/project folder.
- Transfer folder: modules can pass rendered images to each other through
  `Documents/MaskLabStudio/Transfers`.

## Why modular

Masking, background removal, and mockup rendering use different engines and can become
heavy. Keeping them separate allows us to connect or replace engines without breaking the
whole product.

## Next planned steps

1. Add a shared project document format.
2. Add project save/load for mask and mockup sessions.
3. Connect the first real background-removal engine.
4. Add module-to-main image exchange.
5. Add mockup templates, perspective placement, and deformation tools.

## Background module status

The first background module window is now active. It can load an image, create a
transparent PNG, replace the background with a color or image, blend soft shadow/edge
areas into the new background, preview it on a checkerboard when transparent, and save
the result. It can also send the current result directly to Masks or Mockups.

Current processing modes:

- `rembg`, when installed, is used as the preferred AI engine.
- `fast-border` is a built-in fallback for simple solid backgrounds.

The fallback is intentionally small and fast. It is not meant to replace AI masking for
complex photos, but it keeps the module usable while engines are connected one by one.

## Mask module status

The first mask module is also active. It can load an image, paint a removal mask, paint a
protected foreground mask, restore areas, preview the transparent result, and save either
the resulting PNG or the mask PNG.

This is the non-destructive base for future smart selection engines.

Saved masks can now also be written to the shared mask library at
`Documents/MaskLabStudio/Masks`.

## Mockup module status

The first mockup module is active. It can load a base image, choose a mask from the shared
library, add an image layer, fit it into the mask area, adjust opacity, hide/delete layers,
and save the composed PNG.
