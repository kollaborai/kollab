"""Plugin installation warns when bundled CSS can affect the host UI."""

import json


def test_cli_add_names_unscoped_stylesheet_selectors(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    import kollabor_plugins.cli as cli

    def stage(source, destination, version):
        web = destination / "web" / "dist"
        web.mkdir(parents=True)
        (web / "index.css").write_text("button, [data-plugin=hello] .inside { color: red }\n")
        manifest = {
            "id": "hello",
            "name": "Hello",
            "web": {"style": "web/dist/index.css"},
        }
        (destination / "kollab-plugin.json").write_text(json.dumps(manifest))
        return {
            "source": source,
            "ref": None,
            "commit": "a" * 40,
            "files_sha256": "b" * 64,
            "manifest": manifest,
        }

    monkeypatch.setattr(cli, "stage_git_source", stage)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "no")

    assert cli.main(["add", "https://example.invalid/repo"]) == 1
    output = capsys.readouterr().out
    assert "button" in output
    assert "plugin CSS may affect elements outside" in output


def test_hello_stylesheet_has_no_unscoped_selectors():
    from kollabor_config.config_utils import _get_bundled_dir
    from kollabor_plugins.plugin_styles import unscoped_css_selectors

    hello = _get_bundled_dir("plugins") / "hello"
    manifest = json.loads((hello / "kollab-plugin.json").read_text(encoding="utf-8"))

    assert unscoped_css_selectors(hello, manifest) == []


def test_css_scope_check_handles_comments_negative_scope_and_media_rules(tmp_path):
    from kollabor_plugins.plugin_styles import unscoped_css_selectors

    root = tmp_path / "plugin"
    stylesheet = root / "web" / "dist" / "index.css"
    stylesheet.parent.mkdir(parents=True)
    stylesheet.write_text(
        "/* { fake selector [data-plugin=hello] } */ "
        "button:not([data-plugin=hello]) { color: red } "
        "@media (min-width: 1px) { a { color: blue } } "
        "[data-plugin=hello] .inside { color: green }"
    )

    assert unscoped_css_selectors(root, {"id": "hello", "web": {"style": "web/dist/index.css"}}) == [
        "button:not([data-plugin=hello])",
        "a",
    ]


def test_css_scope_check_flags_global_branch_inside_is(tmp_path):
    from kollabor_plugins.plugin_styles import unscoped_css_selectors

    root = tmp_path / "plugin"
    stylesheet = root / "web" / "dist" / "index.css"
    stylesheet.parent.mkdir(parents=True)
    stylesheet.write_text(":is([data-plugin=hello] .inside, button) { color: red }")

    assert unscoped_css_selectors(root, {"id": "hello", "web": {"style": "web/dist/index.css"}}) == [
        ":is([data-plugin=hello] .inside, button)"
    ]


def test_css_scope_check_handles_starting_style_rules(tmp_path):
    from kollabor_plugins.plugin_styles import unscoped_css_selectors

    root = tmp_path / "plugin"
    stylesheet = root / "web" / "dist" / "index.css"
    stylesheet.parent.mkdir(parents=True)
    stylesheet.write_text("@starting-style { button { color: red } }")

    assert unscoped_css_selectors(root, {"id": "hello", "web": {"style": "web/dist/index.css"}}) == [
        "button"
    ]


def test_css_scope_check_handles_scope_at_rule_roots(tmp_path):
    from kollabor_plugins.plugin_styles import unscoped_css_selectors

    root = tmp_path / "plugin"
    stylesheet = root / "web" / "dist" / "index.css"
    stylesheet.parent.mkdir(parents=True)
    stylesheet.write_text(
        "@scope (.plugin-area) { button { color: red } } "
        "@scope ([data-plugin=hello]) { a { color: blue } }"
    )

    assert unscoped_css_selectors(root, {"id": "hello", "web": {"style": "web/dist/index.css"}}) == [
        "button"
    ]
