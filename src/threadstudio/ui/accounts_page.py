"""Social Channels & Multi-Browser Profiles management page (Camoufox & Donut)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import threading

from fluent_blue import (
    Avatar,
    Badge,
    Button,
    Checkbox,
    CollapsiblePanel,
    FormField,
    IconButton,
    Input,
    MessageDialog,
    NumberInput,
    Panel,
    ScrollArea,
    SearchInput,
    Select,
    Stack,
    Text,
    ThemeManager,
    Toast,
)
from fluent_blue.compatibility.qt import (
    QAbstractItemView,
    QDialog,
    QHeaderView,
    QHBoxLayout,
    QPixmap,
    QTableWidget,
    QTableWidgetItem,
    QtCore,
    QVBoxLayout,
    QWidget,
)
from playwright.sync_api import BrowserContext
import requests

from ..core.config import AppSettings
from ..services.browser_provider import (
    BrowserProfile,
    BrowserProvider,
    get_provider,
    list_providers,
    register_provider,
)
from ..services.camoufox_provider import CamoufoxProvider
from ..services.channel_store import (
    ChannelStore,
    PLATFORM_LABELS,
    SocialChannel,
    get_scanner,
    list_registered_scanners,
)
from ..services.donut_client import DonutPlanRequiredError
from ..services.donut_provider import DonutProvider
from ..services.scanners_builtin import scan_profile_with_uploaders

Signal = getattr(QtCore, "pyqtSignal", None) or getattr(QtCore, "Signal")
logger = logging.getLogger("threadstudio")


class _AccountsUiBridge(QtCore.QObject):
    profiles_loaded = Signal(str, list, str)  # provider_id, profiles, error_msg
    profile_action_done = Signal(str, str, bool, str)  # action, profile_name, ok, message
    scan_progress = Signal(str)  # live status text
    scan_profile_done = Signal(list)  # channels found for one profile
    scan_finished = Signal(list, str)  # all discovered_channels, message
    avatar_loaded = Signal(str, bytes)  # avatar_url, image_bytes


def _format_ts(epoch: int | None) -> str:
    if not epoch:
        return "—"
    try:
        return datetime.fromtimestamp(int(epoch)).strftime("%d/%m %H:%M")
    except Exception:
        return "—"


def _style_table(table: QTableWidget) -> None:
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(False)
    table.setShowGrid(False)
    table.setStyleSheet(
        """
        QTableWidget {
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 8px;
            background: rgba(255, 255, 255, 0.02);
            alternate-background-color: rgba(255, 255, 255, 0.035);
            gridline-color: transparent;
        }
        QTableWidget::item {
            padding: 6px 10px;
        }
        QHeaderView::section {
            padding: 8px 10px;
            border: none;
            border-bottom: 1px solid rgba(255, 255, 255, 0.10);
            background: rgba(255, 255, 255, 0.04);
            font-weight: 600;
        }
        """
    )


class _CreateCamoufoxProfileDialog(QDialog):
    """Dialog to create a new local Camoufox profile."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tạo Profile Camoufox Mới")
        self.resize(440, 270)
        self.profile_name = ""
        self.proxy_url = ""
        self.os_name = "macos"

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        self._name_input = Input(placeholder="VD: yt-kenh-chinh@gmail.com")
        root.addWidget(FormField("Tên Profile *", self._name_input))

        self._proxy_input = Input(placeholder="http://user:pass@ip:port (Để trống nếu dùng Direct IP)")
        root.addWidget(FormField("Proxy (Tuỳ chọn)", self._proxy_input))

        self._os_select = Select(
            options=[("macOS", "macos"), ("Windows", "windows"), ("Linux", "linux")],
            value="macos",
        )
        root.addWidget(FormField("Hệ điều hành giả lập", self._os_select))

        btn_row = Stack(direction="horizontal", spacing=2)
        btn_row.add_stretch(1)
        btn_cancel = Button("Hủy", variant="ghost")
        btn_ok = Button("Tạo Profile", variant="primary", icon="plus")
        btn_row.add(btn_cancel)
        btn_row.add(btn_ok)
        root.addWidget(btn_row)

        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._on_save)

    def _on_save(self) -> None:
        name = self._name_input.text().strip()
        if not name:
            MessageDialog(self, title="Thiếu tên", message="Vui lòng nhập tên Profile.", variant="warning").exec()
            return
        self.profile_name = name
        self.proxy_url = self._proxy_input.text().strip()
        self.os_name = str(self._os_select.value() or "macos")
        self.accept()


class _ManualChannelDialog(QDialog):
    """Lightweight dialog to add a SocialChannel manually."""

    def __init__(self, profiles: list[BrowserProfile], provider_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Thêm Kênh Mạng Xã Hội")
        self.resize(440, 340)
        self._provider_id = provider_id
        self.created_channel: SocialChannel | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        platform_opts = [(v, k) for k, v in PLATFORM_LABELS.items()]
        self._platform_select = Select(options=platform_opts, value="youtube")
        root.addWidget(FormField("Nền tảng", self._platform_select))

        profile_opts = [(f"{p.name} ({'Đang chạy' if p.is_running else 'Đã tắt'})", p.id) for p in profiles]
        self._profile_select = Select(
            options=profile_opts or [("Chưa có profile", "")],
            value=profile_opts[0][1] if profile_opts else "",
        )
        root.addWidget(FormField("Profile chủ quản", self._profile_select))

        self._account_id_input = Input(placeholder="VD: UCxxxx (YouTube) hoặc username (TikTok)")
        root.addWidget(FormField("Account / Channel ID *", self._account_id_input))

        self._name_input = Input(placeholder="Tên hiển thị của kênh")
        root.addWidget(FormField("Tên kênh *", self._name_input))

        self._handle_input = Input(placeholder="@handle (tuỳ chọn)")
        root.addWidget(FormField("Handle", self._handle_input))

        btn_row = Stack(direction="horizontal", spacing=2)
        btn_row.add_stretch(1)
        btn_cancel = Button("Hủy", variant="ghost")
        btn_save = Button("Lưu Kênh", variant="primary", icon="check")
        btn_row.add(btn_cancel)
        btn_row.add(btn_save)
        root.addWidget(btn_row)

        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._on_save)

    def _on_save(self) -> None:
        platform = str(self._platform_select.value() or "youtube")
        profile_id = str(self._profile_select.value() or "").strip()
        account_id = self._account_id_input.text().strip()
        display_name = self._name_input.text().strip()
        handle = self._handle_input.text().strip()

        if not profile_id or not account_id or not display_name:
            MessageDialog(
                self,
                title="Thiếu thông tin",
                message="Vui lòng chọn Profile và nhập đầy đủ Account ID, Tên kênh.",
                variant="warning",
            ).exec()
            return

        self.created_channel = SocialChannel(
            platform=platform,
            account_id=account_id,
            display_name=display_name,
            handle=handle,
            profile_id=profile_id,
            provider_id=self._provider_id,
        )
        self.accept()


class _ScanChannelsDialog(QDialog):
    """Dialog to choose target profiles, platforms, and concurrency before scanning."""

    def __init__(self, profiles: list[BrowserProfile], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quét Kênh Từ Browser Profile")
        self.resize(450, 290)
        self.selected_profile_ids: list[str] = []
        self.selected_platforms: list[str] = []
        self.concurrency: int = 2
        self._all_ids = [p.id for p in profiles]
        self._running_ids = [p.id for p in profiles if p.is_running]

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        target_opts: list[tuple[str, str]] = []
        if self._running_ids:
            target_opts.append((f"Tất cả profile đang chạy ({len(self._running_ids)})", "__all_running__"))
        if profiles:
            target_opts.append((f"Tất cả profile hiện có ({len(profiles)})", "__all_profiles__"))
        for p in profiles:
            tag = "Đang chạy" if p.is_running else "Đã tắt"
            target_opts.append((f"{p.name} ({tag})", p.id))

        default_val = "__all_running__" if self._running_ids else ("__all_profiles__" if profiles else "")
        self._target_select = Select(
            options=target_opts or [("Chưa có profile nào", "")],
            value=default_val,
        )
        root.addWidget(FormField("Profile cần quét", self._target_select))

        plat_row = Stack(direction="horizontal", spacing=3, align="center")
        self._chk_map: dict[str, Checkbox] = {}
        for plat in list_registered_scanners():
            chk = Checkbox(PLATFORM_LABELS.get(plat, plat.capitalize()), checked=True)
            self._chk_map[plat] = chk
            plat_row.add(chk)
        plat_row.add_stretch(1)
        root.addWidget(FormField("Nền tảng cần quét", plat_row))

        self._concurrency_spin = NumberInput(value=2, minimum=1, maximum=8, step=1)
        root.addWidget(FormField("Số profile quét cùng lúc", self._concurrency_spin))

        btn_row = Stack(direction="horizontal", spacing=2)
        btn_row.add_stretch(1)
        btn_cancel = Button("Hủy", variant="ghost")
        btn_ok = Button("Bắt Đầu Quét", variant="primary", icon="search")
        btn_row.add(btn_cancel)
        btn_row.add(btn_ok)
        root.addWidget(btn_row)

        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._on_confirm)

    def _on_confirm(self) -> None:
        target = str(self._target_select.value() or "")
        if not target:
            MessageDialog(self, title="Chưa có Profile", message="Không có profile nào để quét.", variant="warning").exec()
            return

        plats = [p for p, chk in self._chk_map.items() if chk.isChecked()]
        if not plats:
            MessageDialog(self, title="Chưa chọn nền tảng", message="Vui lòng chọn ít nhất 1 nền tảng.", variant="warning").exec()
            return

        if target == "__all_running__":
            self.selected_profile_ids = list(self._running_ids)
        elif target == "__all_profiles__":
            self.selected_profile_ids = list(self._all_ids)
        else:
            self.selected_profile_ids = [target]

        self.selected_platforms = plats
        self.concurrency = max(1, int(self._concurrency_spin.value()))
        self.accept()


class AccountsPage(ScrollArea):
    """Two-tier page: Social Channels (top) + Collapsible Browser Profiles (bottom)."""

    def __init__(
        self,
        settings: AppSettings,
        ui_pool: ThreadPoolExecutor,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self._ui_pool = ui_pool
        self._store = ChannelStore()
        self._profiles: list[BrowserProfile] = []
        self._avatar_cache: dict[str, QPixmap] = {}
        self._avatar_inflight: set[str] = set()
        self._bridge = _AccountsUiBridge(self)

        # Register built-in BrowserProviders
        if get_provider("camoufox") is None:
            register_provider(CamoufoxProvider())
        if get_provider("donut") is None:
            register_provider(DonutProvider(self.settings))

        self._build_ui()
        self._wire_signals()

    def active_provider(self) -> BrowserProvider:
        pid = self.settings.browser_provider or "camoufox"
        prov = get_provider(pid)
        if prov is None:
            prov = get_provider("camoufox") or list_providers()[0]
        return prov

    def shutdown(self) -> None:
        """Close any running Camoufox actor sessions when the studio exits."""
        cam = get_provider("camoufox")
        if isinstance(cam, CamoufoxProvider):
            cam.kill_all()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        container = QWidget()
        col = QVBoxLayout(container)
        col.setContentsMargins(0, 0, ThemeManager.spacing(2), 0)
        col.setSpacing(ThemeManager.spacing(3))

        # --- Top Section: Social Channels ---
        self._btn_scan_channels = Button("Quét Kênh", variant="primary", size="small", icon="search")
        self._btn_add_channel = Button("Thêm Thủ Công", variant="secondary", size="small", icon="plus")
        self._btn_refresh_all = Button("Làm Mới", variant="outline", size="small", icon="refresh")

        channels_panel = Panel(
            title="Kênh Mạng Xã Hội (Tài Khoản Đăng Bài)",
            actions=[self._btn_scan_channels, self._btn_add_channel, self._btn_refresh_all],
            padding=3,
        )

        filter_row = Stack(direction="horizontal", spacing=2, align="center")
        platform_opts = [("Tất cả nền tảng", "all")] + [(v, k) for k, v in PLATFORM_LABELS.items()]
        self._platform_filter = Select(options=platform_opts, value="all", size="small")
        self._platform_filter.setFixedWidth(180)
        self._channel_search = SearchInput(placeholder="Tìm tên kênh, @handle, ID...")
        self._channels_count_badge = Badge("0 kênh", variant="info")

        filter_row.add(self._platform_filter)
        filter_row.add(self._channel_search, 1)
        filter_row.add(self._channels_count_badge)
        channels_panel.add(filter_row)

        self._scan_status_lbl = Text("", color="text-secondary")
        self._scan_status_lbl.setVisible(False)
        channels_panel.add(self._scan_status_lbl)

        self._channels_table = QTableWidget(0, 7)
        self._channels_table.setHorizontalHeaderLabels(
            ["Nền tảng", "Kênh", "Handle", "Account ID", "Profile Chủ Quản", "Quét Lần Cuối", "Thao tác"]
        )
        _style_table(self._channels_table)
        self._channels_table.setMinimumHeight(260)
        ch_hdr = self._channels_table.horizontalHeader()
        ch_hdr.setMinimumSectionSize(72)
        ch_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self._channels_table.setColumnWidth(0, 100)
        ch_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        ch_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self._channels_table.setColumnWidth(2, 155)
        ch_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self._channels_table.setColumnWidth(3, 195)
        ch_hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self._channels_table.setColumnWidth(4, 210)
        ch_hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self._channels_table.setColumnWidth(5, 145)
        ch_hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self._channels_table.setColumnWidth(6, 92)
        channels_panel.add(self._channels_table)
        tbl_idx = channels_panel.body.indexOf(self._channels_table)
        if tbl_idx >= 0:
            channels_panel.body.setStretch(tbl_idx, 1)

        col.addWidget(channels_panel, 1)

        # --- Bottom Section: Collapsible Browser Profiles ---
        self._profiles_panel = CollapsiblePanel(
            title="Quản Lý Browser Profiles (Camoufox / Donut)",
            expanded=False,
            padding=3,
        )

        # Add Refresh button on the right side of the CollapsiblePanel header
        hdr_row = QHBoxLayout(self._profiles_panel.header)
        hdr_row.setContentsMargins(0, 2, 8, 2)
        hdr_row.addStretch(1)
        self._btn_refresh_profiles = IconButton(
            icon="refresh",
            tooltip="Làm mới danh sách profile",
        )
        hdr_row.addWidget(self._btn_refresh_profiles)

        profile_top_row = Stack(direction="horizontal", spacing=2, align="center")
        provider_opts = [(p.display_name, p.provider_id) for p in list_providers()]
        current_pid = self.settings.browser_provider if get_provider(self.settings.browser_provider) else "camoufox"
        self._provider_select = Select(options=provider_opts, value=current_pid, size="small")
        self._provider_select.setFixedWidth(240)

        self._provider_status_badge = Badge("Sẵn sàng", variant="neutral")
        self._profiles_summary_txt = Text("", color="text-secondary")
        self._btn_create_profile = Button("Tạo Profile", variant="primary", size="small", icon="plus")

        profile_top_row.add(self._provider_select)
        profile_top_row.add(self._provider_status_badge)
        profile_top_row.add(self._profiles_summary_txt, 1)
        profile_top_row.add(self._btn_create_profile)
        self._profiles_panel.add(profile_top_row)

        self._provider_hint_txt = Text("", color="text-secondary", wrap=True)
        self._profiles_panel.add(self._provider_hint_txt)

        self._profiles_table = QTableWidget(0, 5)
        self._profiles_table.setHorizontalHeaderLabels(
            ["Tên Profile", "Trạng thái", "Proxy", "Lần mở cuối", "Thao tác"]
        )
        _style_table(self._profiles_table)
        self._profiles_table.setMinimumHeight(230)
        pr_hdr = self._profiles_table.horizontalHeader()
        pr_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        pr_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        pr_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        pr_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        pr_hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self._profiles_table.setColumnWidth(4, 225)
        self._profiles_panel.add(self._profiles_table)

        col.addWidget(self._profiles_panel, 0)
        self.setWidget(container)
        self._sync_provider_ui()

    def _wire_signals(self) -> None:
        self._btn_refresh_all.clicked.connect(self.refresh_profiles)
        self._btn_refresh_profiles.clicked.connect(self.refresh_profiles)
        self._btn_add_channel.clicked.connect(self._open_add_channel_dialog)
        self._btn_scan_channels.clicked.connect(self._on_scan_channels_clicked)
        self._btn_create_profile.clicked.connect(self._on_create_profile_clicked)
        self._provider_select.value_changed.connect(self._on_provider_changed)

        self._platform_filter.value_changed.connect(lambda *_: self._refresh_channels_table())
        self._channel_search.textChanged.connect(lambda *_: self._refresh_channels_table())

        self._bridge.profiles_loaded.connect(self._on_profiles_loaded)
        self._bridge.profile_action_done.connect(self._on_profile_action_done)
        self._bridge.scan_progress.connect(self._on_scan_progress)
        self._bridge.scan_profile_done.connect(self._on_scan_profile_done)
        self._bridge.scan_finished.connect(self._on_scan_finished)
        self._bridge.avatar_loaded.connect(self._on_avatar_loaded)

    def _sync_provider_ui(self) -> None:
        prov = self.active_provider()
        self._btn_create_profile.setVisible(prov.supports_profile_crud)
        if prov.provider_id == "camoufox":
            self._provider_hint_txt.setText(
                "Camoufox (Playwright Native): Tạo profile cục bộ, bấm Start để mở trình duyệt đăng nhập YouTube/TikTok lần đầu, sau đó Quét Kênh."
            )
        else:
            self._provider_hint_txt.setText(
                "Donut Browser (CDP): Nếu Profile đang chạy sẵn thì không cần bấm Start. Nếu gói Donut không hỗ trợ Start qua API (402), hãy tự bật trong app Donut."
            )

    def _on_provider_changed(self, value: object) -> None:
        pid = str(value or "camoufox")
        if pid != self.settings.browser_provider:
            self.settings.browser_provider = pid
            self.settings.save()
        self._sync_provider_ui()
        self.refresh_profiles()

    # ------------------------------------------------------------------
    # Data Loading & Profile Actions
    # ------------------------------------------------------------------

    def refresh_profiles(self) -> None:
        """Fetch latest profiles from the active BrowserProvider."""
        prov = self.active_provider()
        self._provider_status_badge.setText("Đang tải...")
        self._provider_status_badge.set_variant("neutral")

        def _worker() -> None:
            try:
                profiles = prov.list_profiles()
                self._bridge.profiles_loaded.emit(prov.provider_id, profiles, "")
            except Exception as exc:
                self._bridge.profiles_loaded.emit(prov.provider_id, [], str(exc))

        self._ui_pool.submit(_worker)

    def _on_profiles_loaded(self, provider_id: str, profiles: list[BrowserProfile], error_msg: str) -> None:
        if provider_id != self.active_provider().provider_id:
            return
        if error_msg:
            self._profiles = []
            self._provider_status_badge.setText("Lỗi kết nối")
            self._provider_status_badge.set_variant("error")
            self._profiles_summary_txt.setText(error_msg)
            self._render_profiles_table()
            self._refresh_channels_table()
            return

        self._profiles = profiles
        running_cnt = sum(1 for p in profiles if p.is_running)

        self._provider_status_badge.setText(f"{self.active_provider().provider_id.upper()} Online")
        self._provider_status_badge.set_variant("success")
        self._profiles_summary_txt.setText(f"Tổng {len(profiles)} profile · Đang chạy: {running_cnt}")
        self._render_profiles_table()
        self._refresh_channels_table()

    def _render_profiles_table(self) -> None:
        can_crud = self.active_provider().supports_profile_crud
        self._profiles_table.setRowCount(len(self._profiles))
        for row_idx, prof in enumerate(self._profiles):
            self._profiles_table.setRowHeight(row_idx, 42)
            self._profiles_table.setItem(row_idx, 0, QTableWidgetItem(prof.name))
            self._profiles_table.setItem(row_idx, 1, QTableWidgetItem("Đang chạy" if prof.is_running else "Đã tắt"))
            self._profiles_table.setItem(row_idx, 2, QTableWidgetItem(prof.proxy_label))
            self._profiles_table.setItem(row_idx, 3, QTableWidgetItem(_format_ts(prof.last_launch)))

            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(4, 2, 4, 2)
            h.setSpacing(6)

            btn_start = Button("Start", variant="primary", size="small", icon="play")
            btn_kill = Button("Kill", variant="danger", size="small", icon="stop")
            btn_start.setEnabled(not prof.is_running)
            btn_kill.setEnabled(prof.is_running)

            btn_start.clicked.connect(lambda _=False, p=prof: self._on_start_profile(p))
            btn_kill.clicked.connect(lambda _=False, p=prof: self._on_kill_profile(p))

            h.addWidget(btn_start)
            h.addWidget(btn_kill)

            if can_crud:
                btn_del = Button("Xóa", variant="ghost", size="small", icon="trash")
                btn_del.setEnabled(not prof.is_running)
                btn_del.clicked.connect(lambda _=False, p=prof: self._on_delete_profile(p))
                h.addWidget(btn_del)

            self._profiles_table.setCellWidget(row_idx, 4, cell)

    def _on_create_profile_clicked(self) -> None:
        prov = self.active_provider()
        if not isinstance(prov, CamoufoxProvider):
            return
        dlg = _CreateCamoufoxProfileDialog(self.window())
        if not dlg.exec():
            return
        try:
            prof = prov.create_profile(dlg.profile_name, proxy=dlg.proxy_url, os_name=dlg.os_name)
            Toast.show(f"Đã tạo Camoufox profile '{prof.name}'.", parent=self.window(), variant="success")
            self.refresh_profiles()
        except Exception as exc:
            MessageDialog(self.window(), title="Không thể tạo Profile", message=str(exc), variant="error").exec()

    def _on_delete_profile(self, prof: BrowserProfile) -> None:
        prov = self.active_provider()
        if not isinstance(prov, CamoufoxProvider):
            return
        try:
            prov.delete_profile(prof.id)
            Toast.show(f"Đã xóa profile '{prof.name}'.", parent=self.window(), variant="info")
            self.refresh_profiles()
        except Exception as exc:
            MessageDialog(self.window(), title="Không thể xóa Profile", message=str(exc), variant="warning").exec()

    def _on_start_profile(self, profile: BrowserProfile) -> None:
        if profile.is_running:
            Toast.show(f"Profile '{profile.name}' đã đang chạy sẵn.", parent=self.window(), variant="info")
            return

        prov = self.active_provider()
        logger.info("[%s] Đang khởi chạy profile '%s'...", prov.provider_id, profile.name)
        Toast.show(f"Đang mở profile '{profile.name}'...", parent=self.window(), variant="info")

        def _worker() -> None:
            try:
                prov.start_profile(profile.id, headless=False)
                self._bridge.profile_action_done.emit(
                    "start",
                    profile.name,
                    True,
                    f"Đã mở profile '{profile.name}' ({prov.provider_id}).",
                )
            except DonutPlanRequiredError as exc:
                self._bridge.profile_action_done.emit("start_402", profile.name, False, str(exc))
            except Exception as exc:
                self._bridge.profile_action_done.emit("start", profile.name, False, str(exc))

        self._ui_pool.submit(_worker)

    def _on_kill_profile(self, profile: BrowserProfile) -> None:
        if not profile.is_running:
            return
        prov = self.active_provider()
        logger.info("[%s] Đang tắt profile '%s'...", prov.provider_id, profile.name)

        def _worker() -> None:
            try:
                prov.kill_profile(profile.id)
                self._bridge.profile_action_done.emit(
                    "kill",
                    profile.name,
                    True,
                    f"Đã tắt profile '{profile.name}'.",
                )
            except Exception as exc:
                self._bridge.profile_action_done.emit("kill", profile.name, False, str(exc))

        self._ui_pool.submit(_worker)

    def _on_profile_action_done(self, action: str, profile_name: str, ok: bool, message: str) -> None:
        if ok:
            logger.info(message)
            Toast.show(message, parent=self.window(), variant="success")
            self.refresh_profiles()
            return

        logger.error("%s failed for '%s': %s", action, profile_name, message)
        if action == "start_402":
            MessageDialog(
                self.window(),
                title="Không thể tự động bật Profile Donut",
                message=(
                    f"Không thể khởi chạy profile '{profile_name}' qua Donut API.\n\n"
                    f"Chi tiết: {message}\n\n"
                    "Vui lòng mở ứng dụng Donut Browser và bấm Start thủ công, sau đó bấm 'Làm Mới'."
                ),
                variant="warning",
            ).exec()
        else:
            MessageDialog(self.window(), title="Thao tác Profile thất bại", message=message, variant="error").exec()

    # ------------------------------------------------------------------
    # Social Channels Table & Scanning
    # ------------------------------------------------------------------

    def _ensure_avatar_fetched(self, url: str) -> None:
        if not url or url in self._avatar_cache or url in self._avatar_inflight:
            return
        self._avatar_inflight.add(url)

        def _fetch() -> None:
            try:
                resp = requests.get(url, timeout=8)
                if resp.ok and resp.content:
                    self._bridge.avatar_loaded.emit(url, resp.content)
            except Exception:
                pass
            finally:
                self._avatar_inflight.discard(url)

        self._ui_pool.submit(_fetch)

    def _on_avatar_loaded(self, url: str, data: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(data):
            self._avatar_cache[url] = pix
            self._refresh_channels_table()

    def _refresh_channels_table(self) -> None:
        platform = str(self._platform_filter.value() or "all")
        query = self._channel_search.text().strip().lower()
        channels = self._store.list_channels(platform=platform)

        if query:
            channels = [
                ch
                for ch in channels
                if query in ch.display_name.lower()
                or query in ch.handle.lower()
                or query in ch.account_id.lower()
            ]

        profile_map = {p.id: p for p in self._profiles}
        self._channels_count_badge.setText(f"{len(channels)} kênh")
        self._channels_table.setRowCount(len(channels))

        platform_variants = {
            "youtube": "error",
            "tiktok": "info",
            "facebook": "primary",
            "instagram": "warning",
            "threads": "neutral",
        }

        for row_idx, ch in enumerate(channels):
            self._channels_table.setRowHeight(row_idx, 48)

            # Col 0: Platform Badge
            plat_cell = QWidget()
            plat_row = QHBoxLayout(plat_cell)
            plat_row.setContentsMargins(6, 2, 6, 2)
            plat_badge = Badge(ch.platform_label, variant=platform_variants.get(ch.platform, "neutral"))
            plat_row.addWidget(plat_badge)
            plat_row.addStretch(1)
            self._channels_table.setCellWidget(row_idx, 0, plat_cell)

            # Col 1: Channel Avatar Icon + Display Name
            name_cell = QWidget()
            name_row = QHBoxLayout(name_cell)
            name_row.setContentsMargins(6, 2, 6, 2)
            name_row.setSpacing(8)
            pix = self._avatar_cache.get(ch.avatar_url) if ch.avatar_url else None
            if ch.avatar_url and pix is None:
                self._ensure_avatar_fetched(ch.avatar_url)
            avatar = Avatar(name=ch.display_name, image=pix, size="small", shape="circle")
            name_lbl = Text(ch.display_name, wrap=False)
            name_row.addWidget(avatar)
            name_row.addWidget(name_lbl, 1)
            self._channels_table.setCellWidget(row_idx, 1, name_cell)

            self._channels_table.setItem(row_idx, 2, QTableWidgetItem(ch.handle or "—"))
            self._channels_table.setItem(row_idx, 3, QTableWidgetItem(ch.account_id))

            prof = profile_map.get(ch.profile_id)
            if prof:
                prof_label = f"{prof.name} [{prof.provider_id}] ({'Đang chạy' if prof.is_running else 'Đã tắt'})"
            else:
                prof_label = f"{ch.profile_id[:10]} [{ch.provider_id}]" if ch.profile_id else "—"
            self._channels_table.setItem(row_idx, 4, QTableWidgetItem(prof_label))
            self._channels_table.setItem(row_idx, 5, QTableWidgetItem(ch.last_scanned_at.replace("T", " ")))

            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(4, 2, 4, 2)
            btn_del = Button("Xóa", variant="ghost", size="small", icon="trash")
            btn_del.clicked.connect(lambda _=False, uid=ch.uid: self._delete_channel(uid))
            h.addWidget(btn_del)
            self._channels_table.setCellWidget(row_idx, 6, cell)

    def _delete_channel(self, uid: str) -> None:
        if self._store.remove(uid):
            self._refresh_channels_table()
            Toast.show("Đã xóa kênh khỏi danh sách.", parent=self.window(), variant="info")

    def _open_add_channel_dialog(self) -> None:
        dlg = _ManualChannelDialog(self._profiles, self.active_provider().provider_id, self.window())
        if dlg.exec() and dlg.created_channel:
            self._store.upsert(dlg.created_channel)
            self._refresh_channels_table()
            Toast.show(f"Đã thêm kênh {dlg.created_channel.display_name}.", parent=self.window(), variant="success")

    def _on_scan_channels_clicked(self) -> None:
        if not self._profiles:
            MessageDialog(
                self.window(),
                title="Chưa có Profile nào",
                message="Hãy tạo Profile Camoufox mới (hoặc bấm 'Làm Mới' nếu dùng Donut) trước khi quét kênh.",
                variant="warning",
            ).exec()
            return

        dlg = _ScanChannelsDialog(self._profiles, self.window())
        if not dlg.exec():
            return

        prov = self.active_provider()
        profile_map = {p.id: p for p in self._profiles}
        targets = [profile_map[pid] for pid in dlg.selected_profile_ids if pid in profile_map]
        platforms = tuple(dlg.selected_platforms)
        max_workers = min(max(1, dlg.concurrency), len(targets))
        if not targets:
            return

        self._btn_scan_channels.setEnabled(False)
        self._btn_scan_channels.setText("Đang quét...")
        self._scan_status_lbl.setVisible(True)
        self._scan_status_lbl.setText(f"Chuẩn bị quét {len(targets)} profile ({max_workers} luồng)...")
        logger.info(
            "[Quét Kênh] (%s) Bắt đầu quét %d profile (%s) với %d luồng song song...",
            prov.provider_id,
            len(targets),
            ", ".join(platforms),
            max_workers,
        )
        Toast.show(f"Đang quét {len(targets)} profile ({max_workers} luồng)...", parent=self.window(), variant="info")

        def _scan_one(prof: BrowserProfile) -> tuple[list[SocialChannel], list[str], bool]:
            logger.info("[Quét Kênh] Đang mở/kết nối session cho '%s'...", prof.name)

            def _task(context: BrowserContext) -> tuple[list[SocialChannel], list[str]]:
                ch_list: list[SocialChannel] = []
                errs: list[str] = []
                if set(platforms) <= {"youtube", "tiktok"}:
                    found_u, errs_u = scan_profile_with_uploaders(context, prof, platforms=platforms)
                    ch_list.extend(found_u)
                    errs.extend(errs_u)
                else:
                    for plat in platforms:
                        scanner = get_scanner(plat)
                        if scanner is None:
                            continue
                        try:
                            ch_list.extend(scanner.scan(context, prof))
                        except Exception as exc:
                            errs.append(f"{prof.name} [{plat}]: {exc}")
                return ch_list, errs

            try:
                prof_channels, prof_errors = prov.run_in_session(prof.id, _task, auto_start=True, headless=False)
            except Exception as exc:
                logger.warning("[Quét Kênh] Bỏ qua '%s': %s", prof.name, exc)
                return [], [f"{prof.name}: {exc}"], False

            for err in prof_errors:
                logger.error("[Quét Kênh]   ! %s", err)
            for ch in prof_channels:
                logger.info(
                    "[Quét Kênh]   + [%s] %s (%s) · Profile: %s",
                    ch.platform_label,
                    ch.display_name,
                    ch.handle or ch.account_id,
                    prof.name,
                )
            return prof_channels, prof_errors, True

        def _worker() -> None:
            found: list[SocialChannel] = []
            errors: list[str] = []
            total = len(targets)
            finished_count = 0
            success_profiles = 0
            lock = threading.Lock()

            self._bridge.scan_progress.emit(f"Đang quét 0/{total} profile ({max_workers} luồng)...")

            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ts-scan") as pool:
                future_map = {pool.submit(_scan_one, prof): prof for prof in targets}
                for fut in as_completed(future_map):
                    prof = future_map[fut]
                    try:
                        prof_channels, prof_errors, ok = fut.result()
                    except Exception as exc:
                        prof_channels, prof_errors, ok = [], [f"{prof.name}: {exc}"], False

                    with lock:
                        finished_count += 1
                        if ok:
                            success_profiles += 1
                        found.extend(prof_channels)
                        errors.extend(prof_errors)
                        cur = finished_count

                    self._bridge.scan_progress.emit(f"Đã xong {cur}/{total} profile · Tìm thấy {len(found)} kênh...")
                    logger.info("[Quét Kênh] (%d/%d) Hoàn tất '%s': tìm thấy %d kênh.", cur, total, prof.name, len(prof_channels))
                    if prof_channels:
                        self._bridge.scan_profile_done.emit(prof_channels)

            logger.info(
                "[Quét Kênh] Kết thúc: hoàn tất %d/%d profile, tổng cộng %d kênh (%d lỗi).",
                success_profiles,
                total,
                len(found),
                len(errors),
            )
            msg = f"Quét xong {success_profiles}/{total} profile: tìm thấy {len(found)} kênh."
            if errors:
                msg += "\n\nChi tiết lỗi:\n- " + "\n- ".join(errors)
            self._bridge.scan_finished.emit(found, msg)

        self._ui_pool.submit(_worker)

    def _on_scan_progress(self, status: str) -> None:
        self._scan_status_lbl.setVisible(True)
        self._scan_status_lbl.setText(status)

    def _on_scan_profile_done(self, channels: list[SocialChannel]) -> None:
        if channels:
            self._store.upsert_many(channels)
            self._refresh_channels_table()

    def _on_scan_finished(self, channels: list[SocialChannel], message: str) -> None:
        self._btn_scan_channels.setEnabled(True)
        self._btn_scan_channels.setText("Quét Kênh")
        self._scan_status_lbl.setVisible(False)
        self._scan_status_lbl.setText("")
        if channels:
            self._store.upsert_many(channels)
        self.refresh_profiles()
        if "Chi tiết lỗi:" in message:
            MessageDialog(
                self.window(),
                title="Kết quả quét kênh",
                message=message,
                variant="warning" if channels else "error",
            ).exec()
        else:
            Toast.show(message, parent=self.window(), variant="success" if channels else "info")
