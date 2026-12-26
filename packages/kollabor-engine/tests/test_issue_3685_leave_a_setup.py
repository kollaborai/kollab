"""#3685: a setup that nobody needs any more, because voice runs somewhere else now."""

from kollabor_engine.voice_setup import VoiceSetup
from test_issue_2976_voice_setup import (  # noqa: F401
    GB,
    Disk,
    Downloads,
    computer,
    until,
)


async def test_it_ends_and_goes_on_from_there_when_it_is_wanted_again(computer):  # noqa: F811
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    Disk.here = 2 * GB
    await setup.leave()
    left = await setup.status()
    assert (left["state"], left["downloaded"]) == ("needed", 2 * GB), "nobody pressed Pause"
    after_a_restart = VoiceSetup(downloads, computer.root)
    await after_a_restart.resume()
    assert (await after_a_restart.status())["state"] == "needed"
    assert (await setup.start())["state"] == "running"
    downloads.ends.put_nowait(None)
    await until(setup, "ready")
    await setup.leave()
    assert (await setup.status())["state"] == "ready", "what is here stays here"


async def test_what_stopped_it_is_forgotten(computer):  # noqa: F811
    downloads = Downloads()
    setup = VoiceSetup(downloads, computer.root)
    await setup.start()
    downloads.ends.put_nowait(OSError("no space"))
    await until(setup, "error")
    await setup.leave()
    left = await setup.status()
    assert (left["state"], left["problem"]) == ("needed", None)
