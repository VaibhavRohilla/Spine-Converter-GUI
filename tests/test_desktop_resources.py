from fnx_spine_forge.desktop.resources import ApplicationResources


def test_viewer_resources_resolve_from_installed_package() -> None:
    web = ApplicationResources.viewer_web()
    assert (web / "frame.html").is_file()
    assert (web / "runtime-manifest.json").is_file()
