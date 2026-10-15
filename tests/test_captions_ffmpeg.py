from threadstudio.captions.ffmpeg import build_burn_command, escape_filter_path


def test_escape_windows_path():
    assert escape_filter_path("C:\\subs\\it's.srt") in ("C\\:/subs/it\\'s.srt", "C\\:\\\\subs\\\\it\\'s.srt")


def test_build_srt_command():
    cmd = build_burn_command("in.mp4", "sub.srt", "out.mp4", force_style="Fontsize=24")
    assert cmd[:4] == ["ffmpeg", "-y", "-i", "in.mp4"]
    assert cmd[cmd.index("-vf") + 1] == "subtitles='sub.srt':force_style='Fontsize=24'"
    assert "libx264" in cmd and cmd[-1] == "out.mp4"


def test_build_ass_command_with_nvenc():
    cmd = build_burn_command("in.mp4", "sub.ass", "out.mp4", encoder="h264_nvenc", fonts_dir="fonts")
    assert cmd[cmd.index("-vf") + 1] == "ass='sub.ass':fontsdir='fonts'"
    assert cmd[cmd.index("-c:v") + 1] == "h264_nvenc"
