from scripts.readme_shots import ui_stack


def test_sandbox_denies_only_listing_both_hub_roots():
    cmd = ui_stack.sandbox_cmd()
    assert cmd[:2] == ["/usr/bin/sandbox-exec", "-p"]
    rule = cmd[2]
    for root in ("/private/tmp/kollabor-hub", "/private/tmp/kollabor-hub-dev"):
        assert f'(deny file-read-data (literal "{root}"))' in rule
    assert "(subpath " not in rule
