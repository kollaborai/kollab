from plugins.resume_conversation_plugin import ResumeConversationPlugin


def test_session_title_uses_windows_project_basename_without_sending_full_path():
    plugin = ResumeConversationPlugin()
    session = {
        "working_directory": r"C:\Users\person\client",
        "topics": ["café"],
    }

    prompt = plugin._session_title_prompt([session])

    assert "Project: client" in prompt
    assert r"C:\Users\person\client" not in prompt
    assert "café" in prompt
    assert plugin._fallback_session_title(session) == "Café - client"
