"""Popup dialog for selecting target channels and configuring post details."""
from __future__ import annotations

import datetime as dt
import urllib.request
from pathlib import Path

from fluent_blue import (
    Avatar,
    Badge,
    Button,
    Checkbox,
    DatePicker,
    FilePicker,
    FormField,
    Input,
    MessageDialog,
    ScrollArea,
    SearchInput,
    Select,
    Stack,
    Text,
    TextArea,
    TimePicker,
)
from fluent_blue.compatibility.qt import (
    QDialog,
    QHBoxLayout,
    QObject,
    QPixmap,
    QRunnable,
    Qt,
    QThreadPool,
    QVBoxLayout,
    QWidget,
    Signal,
)

from ..services.browser_provider import BrowserProfile
from ..services.channel_store import PLATFORM_LABELS, SocialChannel
from ..services.publisher import PublishRequest

_AVATAR_CACHE: dict[str, QPixmap] = {}


class _AvatarSignals(QObject):
    loaded = Signal(str, bytes)


class _AvatarFetchTask(QRunnable):
    """Fetch remote avatar bytes off the GUI thread."""

    def __init__(self, url: str, signals: _AvatarSignals) -> None:
        super().__init__()
        self._url = url
        self._signals = signals

    def run(self) -> None:
        try:
            req = urllib.request.Request(self._url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read()
            if data:
                self._signals.loaded.emit(self._url, data)
        except Exception:
            pass


class PublishDialog(QDialog):
    """Modal dialog to pick one or more SocialChannels and configure upload metadata."""

    def __init__(
        self,
        *,
        channels: list[SocialChannel],
        profiles_by_id: dict[str, BrowserProfile],
        video_path: str,
        default_title: str = "",
        default_description: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Đăng Video Lên Kênh Mạng Xã Hội")
        self.resize(640, 700)
        self._channels = channels
        self._profiles_by_id = profiles_by_id
        self._video_path = video_path
        self._channel_checks: list[tuple[SocialChannel, Checkbox, QWidget]] = []
        self._avatars_by_url: dict[str, list[Avatar]] = {}
        self._avatar_signals = _AvatarSignals(self)
        self._avatar_signals.loaded.connect(self._on_avatar_loaded)

        self.selected_channels: list[SocialChannel] = []
        self.publish_request: PublishRequest | None = None

        self._build_ui(default_title, default_description)

    def _build_ui(self, default_title: str, default_description: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        # Video file info
        video_name = Path(self._video_path).name
        root.addWidget(Text(f"Video: {video_name}", style="heading-5"))

        # Channel multi-select section
        ch_header = Stack(direction="horizontal", spacing=2, align="center")
        ch_header.add(Text("Chọn kênh muốn đăng *", style="label"))
        ch_header.add_stretch(1)
        btn_sel_all = Button("Chọn tất cả", variant="ghost", size="small")
        btn_clear_all = Button("Bỏ chọn", variant="ghost", size="small")
        ch_header.add(btn_sel_all)
        ch_header.add(btn_clear_all)
        root.addWidget(ch_header)

        filter_row = Stack(direction="horizontal", spacing=2)
        plat_opts = [("Tất cả nền tảng", "all")] + [(v, k) for k, v in PLATFORM_LABELS.items()]
        self._plat_filter = Select(options=plat_opts, value="all", size="small")
        self._plat_filter.setFixedWidth(160)
        self._search_input = SearchInput(placeholder="Tìm kênh, @handle...")
        filter_row.add(self._plat_filter)
        filter_row.add(self._search_input, 1)
        root.addWidget(filter_row)

        ch_scroll = ScrollArea()
        ch_scroll.setMinimumHeight(170)
        ch_scroll.setMaximumHeight(220)
        ch_holder = QWidget()
        ch_col = QVBoxLayout(ch_holder)
        ch_col.setContentsMargins(6, 6, 6, 6)
        ch_col.setSpacing(6)

        if not self._channels:
            ch_col.addWidget(
                Text(
                    "Chưa có kênh nào. Hãy vào 'Tài Khoản · Kênh' và bấm 'Quét Kênh' trước.",
                    color="text-secondary",
                    wrap=True,
                )
            )
        else:
            for ch in self._channels:
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(4, 3, 4, 3)
                row_l.setSpacing(10)

                # Col 1: Checkbox
                chk = Checkbox("", checked=False)
                chk.setFixedWidth(24)

                # Col 2: Platform badge (fixed width for vertical alignment)
                badge_wrap = QWidget()
                badge_wrap.setFixedWidth(78)
                badge_l = QHBoxLayout(badge_wrap)
                badge_l.setContentsMargins(0, 0, 0, 0)
                badge = Badge(ch.platform_label, variant="info" if ch.platform == "tiktok" else "error")
                badge_l.addWidget(badge, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

                # Col 3: Channel avatar
                avatar = Avatar(name=ch.display_name, size=28, shape="circle")
                if ch.avatar_url:
                    self._bind_avatar(avatar, ch.avatar_url)

                # Col 4: Channel text
                prof = self._profiles_by_id.get(ch.profile_id)
                prof_name = prof.name if prof else ch.profile_id[:10]
                label = f"{ch.display_name} ({ch.handle or ch.account_id}) · [{prof_name}]"
                txt = Text(label)
                txt.setCursor(Qt.CursorShape.PointingHandCursor)
                txt.mousePressEvent = lambda _ev, c=chk: c.setChecked(not c.isChecked())  # type: ignore[method-assign]

                row_l.addWidget(chk, 0, Qt.AlignmentFlag.AlignVCenter)
                row_l.addWidget(badge_wrap, 0, Qt.AlignmentFlag.AlignVCenter)
                row_l.addWidget(avatar, 0, Qt.AlignmentFlag.AlignVCenter)
                row_l.addWidget(txt, 1, Qt.AlignmentFlag.AlignVCenter)
                ch_col.addWidget(row_w)
                self._channel_checks.append((ch, chk, row_w))
        ch_col.addStretch(1)
        ch_scroll.setWidget(ch_holder)
        root.addWidget(ch_scroll)

        # Post metadata form
        self._title_input = Input(text=default_title, placeholder="Tiêu đề video (tối đa 100 ký tự cho YouTube)")
        root.addWidget(FormField("Tiêu đề *", self._title_input))

        self._desc_area = TextArea(
            text=default_description,
            placeholder="Mô tả chi tiết (dùng cho YouTube)...",
            rows=3,
        )
        root.addWidget(FormField("Mô tả", self._desc_area))

        row_meta = Stack(direction="horizontal", spacing=2)
        self._keywords_input = Input(placeholder="shorts, threads, review (cách nhau bằng dấu phẩy)")
        self._visibility_select = Select(
            options=[
                ("Công khai (Public)", "PUBLIC"),
                ("Riêng tư (Private)", "PRIVATE"),
                ("Không công khai / Bạn bè (Unlisted)", "UNLISTED"),
            ],
            value="PRIVATE",
        )
        row_meta.add(FormField("Từ khóa / Hashtags", self._keywords_input), 2)
        row_meta.add(FormField("Chế độ hiển thị", self._visibility_select), 1)
        root.addWidget(row_meta)

        now_plus_1h = dt.datetime.now() + dt.timedelta(hours=1)
        rounded_min = (now_plus_1h.minute // 5) * 5
        default_time = dt.time(now_plus_1h.hour, rounded_min)

        self._chk_schedule = Checkbox("Hẹn giờ đăng", checked=False)
        self._date_picker = DatePicker(
            date=now_plus_1h.date(),
            minimum=dt.date.today(),
            display_format="%Y-%m-%d",
            placeholder="Chọn ngày",
        )
        self._time_picker = TimePicker(
            time=default_time,
            minute_step=5,
            display_format="%H:%M",
            placeholder="Chọn giờ",
        )
        self._date_picker.setEnabled(False)
        self._time_picker.setEnabled(False)
        self._chk_schedule.toggled.connect(self._on_schedule_toggled)

        sched_box = Stack(direction="horizontal", spacing=2, align="center")
        sched_box.add(self._chk_schedule)
        sched_box.add(self._date_picker, 1)
        sched_box.add(self._time_picker, 1)

        row_sched = Stack(direction="horizontal", spacing=2)
        self._thumb_picker = FilePicker(
            mode="open",
            filter="Images (*.png *.jpg *.jpeg *.webp)",
            placeholder="Tuỳ chọn ảnh bìa / thumbnail",
            button_text="Chọn ảnh",
        )
        row_sched.add(FormField("Lịch đăng", sched_box), 2)
        row_sched.add(FormField("Thumbnail (Tuỳ chọn)", self._thumb_picker), 1)
        root.addWidget(row_sched)

        self._chk_dry_run = Checkbox("Chạy thử (Dry-run: chỉ điền form, không bấm Đăng thật)", checked=False)
        root.addWidget(self._chk_dry_run)

        # Action buttons
        btn_row = Stack(direction="horizontal", spacing=2)
        btn_row.add_stretch(1)
        btn_cancel = Button("Hủy", variant="ghost")
        btn_publish = Button("Đăng Bài", variant="primary", icon="upload")
        btn_row.add(btn_cancel)
        btn_row.add(btn_publish)
        root.addWidget(btn_row)

        btn_cancel.clicked.connect(self.reject)
        btn_publish.clicked.connect(self._on_publish_clicked)
        btn_sel_all.clicked.connect(lambda: self._set_all_visible_checked(True))
        btn_clear_all.clicked.connect(lambda: self._set_all_visible_checked(False))
        self._plat_filter.value_changed.connect(lambda *_: self._apply_channel_filter())
        self._search_input.textChanged.connect(lambda *_: self._apply_channel_filter())

    def _bind_avatar(self, avatar: Avatar, url: str) -> None:
        if url in _AVATAR_CACHE:
            avatar.set_image(_AVATAR_CACHE[url])
            return
        if url.startswith("data:") or not url.startswith("http"):
            return
        already_queued = url in self._avatars_by_url
        self._avatars_by_url.setdefault(url, []).append(avatar)
        if not already_queued:
            QThreadPool.globalInstance().start(_AvatarFetchTask(url, self._avatar_signals))

    def _on_avatar_loaded(self, url: str, data: bytes) -> None:
        pix = QPixmap()
        if not pix.loadFromData(data):
            return
        _AVATAR_CACHE[url] = pix
        for av in self._avatars_by_url.pop(url, []):
            try:
                av.set_image(pix)
            except RuntimeError:
                pass

    def _on_schedule_toggled(self, checked: bool) -> None:
        self._date_picker.setEnabled(checked)
        self._time_picker.setEnabled(checked)

    def _apply_channel_filter(self) -> None:
        plat = str(self._plat_filter.value() or "all")
        q = self._search_input.text().strip().lower()
        for ch, _chk, row_w in self._channel_checks:
            match_plat = plat == "all" or ch.platform == plat
            match_q = (
                not q
                or q in ch.display_name.lower()
                or q in ch.handle.lower()
                or q in ch.account_id.lower()
            )
            row_w.setVisible(match_plat and match_q)

    def _set_all_visible_checked(self, checked: bool) -> None:
        for _ch, chk, row_w in self._channel_checks:
            if not row_w.isHidden():
                chk.setChecked(checked)

    def _on_publish_clicked(self) -> None:
        chosen = [ch for ch, chk, _w in self._channel_checks if chk.isChecked()]
        if not chosen:
            MessageDialog(
                self,
                title="Chưa chọn kênh",
                message="Vui lòng chọn ít nhất 1 kênh để đăng bài.",
                variant="warning",
            ).exec()
            return

        title = self._title_input.text().strip()
        if not title:
            MessageDialog(
                self,
                title="Thiếu tiêu đề",
                message="Vui lòng nhập tiêu đề video.",
                variant="warning",
            ).exec()
            return

        raw_kw = self._keywords_input.text().strip()
        keywords = [k.strip() for k in raw_kw.split(",") if k.strip()] if raw_kw else []
        visibility = str(self._visibility_select.value() or "PRIVATE")

        publish_at: str | None = None
        if self._chk_schedule.isChecked():
            picked_date = self._date_picker.date()
            picked_time = self._time_picker.time()
            if not picked_date or not picked_time:
                MessageDialog(
                    self,
                    title="Thiếu thời gian hẹn đăng",
                    message="Vui lòng chọn đầy đủ ngày và giờ hẹn đăng.",
                    variant="warning",
                ).exec()
                return
            local_tz = dt.datetime.now().astimezone().tzinfo
            scheduled_dt = dt.datetime.combine(picked_date, picked_time, tzinfo=local_tz)
            if scheduled_dt <= dt.datetime.now().astimezone():
                MessageDialog(
                    self,
                    title="Thời gian không hợp lệ",
                    message="Thời gian hẹn đăng phải ở tương lai.",
                    variant="warning",
                ).exec()
                return
            publish_at = scheduled_dt.isoformat()

        thumb = self._thumb_picker.path().strip() or None

        self.selected_channels = chosen
        self.publish_request = PublishRequest(
            video_path=self._video_path,
            title=title,
            description=self._desc_area.toPlainText().strip(),
            keywords=keywords,
            visibility=visibility,
            publish_at=publish_at,
            thumbnail_path=thumb,
            dry_run=self._chk_dry_run.isChecked(),
        )
        self.accept()
