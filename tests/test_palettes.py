from xlights_mcp.xlights.palettes import ColorPalette


def test_palette_string_round_trips():
    p = ColorPalette(colors=["#FF0000", "#00FF00", "#FFFFFF"],
                     active_colors=[1, 2, 3], brightness=35)
    assert ColorPalette.from_xlights_string(p.to_xlights_string()) == p


def test_palette_reads_colors_checkboxes_and_brightness():
    s = ("C_BUTTON_Palette1=#FF0000,C_BUTTON_Palette2=#00FF00,"
         "C_CHECKBOX_Palette1=1,C_SLIDER_Brightness=35")
    p = ColorPalette.from_xlights_string(s)
    assert p.colors[:2] == ["#FF0000", "#00FF00"]
    assert p.active_colors == [1]
    assert p.brightness == 35
