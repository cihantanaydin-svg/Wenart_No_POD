from wenart2 import tools


def test_tools_return_executables_or_none():
    for path in (tools.dwg2dxf(), tools.blender()):
        assert path is None or path.endswith(("dwg2dxf", "blender", "blender-bin"))
