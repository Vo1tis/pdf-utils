"""Normalize a private working copy of a DXF before plotting with LibreCAD."""

import sys
from pathlib import Path

import ezdxf

DEFAULT_PLOT_LINEWEIGHT = 18  # DXF stores lineweight in hundredths of a millimeter.


def prepare_plot_dxf(path: Path) -> None:
    from ezdxf.lldxf.const import LINEWEIGHT_BYBLOCK, LINEWEIGHT_BYLAYER, LINEWEIGHT_DEFAULT

    try:
        drawing = ezdxf.readfile(path)
    except ezdxf.DXFStructureError:
        from ezdxf import recover

        drawing, _ = recover.readfile(path)

    if drawing.dxfversion == ezdxf.DXF12:
        drawing.dxfversion = ezdxf.DXF2000

    default_weights = (LINEWEIGHT_DEFAULT, 0)
    for layer in drawing.layers:
        if layer.dxf.lineweight in default_weights:
            layer.dxf.lineweight = DEFAULT_PLOT_LINEWEIGHT

    for block in drawing.blocks:
        for dimension in block.query("DIMENSION"):
            if not dimension.get_geometry_block():
                continue
            layer = dimension.dxf.layer
            lineweight = dimension.dxf.get("lineweight", LINEWEIGHT_BYLAYER)
            linetype = dimension.dxf.get("linetype", "BYLAYER")
            # Plot the saved dimension primitives so LibreCAD need not rebuild their annotations.
            for primitive in dimension.explode(target_layout=block):
                if primitive.dxftype() == "POINT" and primitive.dxf.layer.casefold() == "defpoints":
                    block.delete_entity(primitive)
                    continue
                if primitive.dxf.layer == "0":
                    primitive.dxf.layer = layer
                if primitive.dxf.get("lineweight", LINEWEIGHT_BYLAYER) == LINEWEIGHT_BYBLOCK:
                    primitive.dxf.lineweight = lineweight
                if primitive.dxf.get("linetype", "BYLAYER").upper() == "BYBLOCK":
                    primitive.dxf.linetype = linetype

        for entity in block:
            if entity.dxf.is_supported("lineweight") and entity.dxf.get("lineweight", LINEWEIGHT_BYLAYER) in default_weights:
                entity.dxf.lineweight = DEFAULT_PLOT_LINEWEIGHT

    # LibreCAD 2.2.1 interprets its paper dimensions in drawing units. Fit-to-page
    # only needs the relative geometry, so give the scratch plot millimeter units.
    drawing.units = ezdxf.units.MM
    drawing.saveas(path)


if __name__ == "__main__":
    prepare_plot_dxf(Path(sys.argv[1]))
