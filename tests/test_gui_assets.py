import ast
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class GuiAssetTests(unittest.TestCase):
    def test_all_referenced_assets_exist(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        names = set(re.findall(r'(?:asset_file|_image_label)\("([^\"]+\.(?:png|ico))"', source))
        self.assertTrue(names)
        self.assertEqual([], sorted(name for name in names if not (ROOT / "assets" / name).is_file()))

    def test_lucide_style_icon_assets_exist(self):
        for name in (
            "sun", "moon", "minimize", "maximize", "x", "chevron-left", "chevron-right",
            "gamepad-2", "lightbulb", "keyboard", "sliders-horizontal", "folder", "activity",
            "volume-2", "volume-x",
        ):
            icon = ROOT / "assets" / "icons" / f"{name}.svg"
            self.assertTrue(icon.is_file(), name)
            self.assertIn("currentColor", icon.read_text(encoding="utf-8"))
        icon_license = ROOT / "assets" / "icons" / "LICENSE"
        icon_notice = ROOT / "assets" / "icons" / "NOTICE.txt"
        self.assertTrue(icon_license.is_file())
        self.assertIn("ISC License", icon_license.read_text(encoding="utf-8"))
        self.assertIn("Feather", icon_notice.read_text(encoding="utf-8"))

    def test_branding_and_version(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('APP_NAME = "KK3 MAX Flow"', source)
        self.assertIn('APP_VERSION = "1.0.0"', source)

    def test_custom_modes_and_firmware_notice_are_removed(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8").lower()
        self.assertNotIn("custom modes", source)
        self.assertNotIn("start_custom_mode", source)
        self.assertNotIn("build_led_frame", source)
        self.assertNotIn("firmware version is not available", source)

    def test_titlebar_does_not_shadow_qwidget_window_method(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        titlebar = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TitleBar")
        assigned = {
            node.attr for node in ast.walk(titlebar)
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
            and isinstance(node.value, ast.Name) and node.value.id == "self"
        }
        self.assertNotIn("window", assigned)
        self.assertIn("main_window", assigned)

    def test_theme_palette_is_applied_before_first_page_render(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        main_window = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "MainWindow"
        )
        constructor = next(
            node for node in main_window.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        calls = [
            node.func.attr for node in ast.walk(constructor)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"
        ]
        self.assertLess(calls.index("_build_window"), calls.index("_apply_theme"))
        self.assertLess(calls.index("_apply_theme"), calls.index("show_page"))

        build_window = next(
            node for node in main_window.body
            if isinstance(node, ast.FunctionDef) and node.name == "_build_window"
        )
        build_window_source = (ROOT / "main.py").read_text(encoding="utf-8")
        build_window_source = build_window_source[
            build_window_source.index("    def _build_window(self):"):
            build_window_source.index("    def toggle_sidebar(self):")
        ]
        self.assertNotIn('self.show_page("Controller")', build_window_source)

    def test_theme_presets_sidebar_and_animations(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        for name in ("Onyx", "Alloy", "Ivory", "Dune"):
            self.assertIn(name, source)
        self.assertIn("def _animate_theme_change", source)
        self.assertIn("def toggle_sidebar", source)
        self.assertIn("def _finish_sidebar_animation", source)
        self.assertNotIn("SkeletonOverlay", source)
        self.assertIn("def _animate_page_transition", source)
        self.assertIn("hoverProgress", source)
        self.assertIn("outlinePhase", source)
        self.assertIn("QConicalGradient", source)
        self.assertIn("class FrameLoopAnimation(QObject):", source)
        self.assertNotIn("QPropertyAnimation", source)
        self.assertIn("FrameLoopAnimation(6400, self.setOutlinePhase, self)", source)
        self.assertIn("setButtonTheme", source)
        self.assertIn("painter.drawText", source)

    def test_lighting_ring_preview_is_pinned_and_effect_order_is_correct(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('sticky.setObjectName("lightingPreviewStrip")', source)
        self.assertIn('self.setFixedSize(72, 72)', source)
        self.assertIn('self.setObjectName("ringPreviewImage")', source)
        self.assertIn('#lightingPreviewStrip {{ background: transparent; border: 0; }}', source)
        self.assertNotIn('#stickyPreview {{', source)
        start = source.index("ring_effect_assets = (", source.index("def _build_lighting"))
        end = source.index("        )", start)
        block = source[start:end]
        expected = [
            '"ouer-ring-five.png"',
            '"ouer-ring-two.png"',
            '"ouer-ring-three.png"',
            '"ouer-ring-four.png"',
            '"ouer-ring-one.png"',
        ]
        positions = [block.index(name) for name in expected]
        self.assertEqual(positions, sorted(positions))

    def test_shoulder_mode_art_order_and_paddles_centered(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        block = source[source.index('self.shoulder_preview_tiles = {}'):source.index('shoulder_text = QLabel', source.index('self.shoulder_preview_tiles = {}'))]
        expected = (
            '("Mode 1", "shoulder-four.png")',
            '("Mode 2", "shoulder-three.png")',
            '("Mode 3", "shoulder-two.png")',
            '("Mode 4", "shoulder-one.png")',
        )
        positions = [block.index(value) for value in expected]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('assistant.png", 220, 118), 0, Qt.AlignHCenter', source)

    def test_horizontal_scrolling_is_disabled_and_stick_previews_are_selection_aware(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)", source)
        self.assertIn("self.dpad_preview = self._selection_tile", source)
        self.assertIn("self.layout_preview = self._selection_tile", source)
        self.assertIn("self.motor_type_preview = self._selection_tile", source)
        self.assertIn("self.motor_strength_preview = self._selection_tile", source)
        self.assertNotIn("motor_art = QGridLayout()", source)
        self.assertNotIn("misc_art = QGridLayout()", source)

    def test_selection_previews_track_live_values(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        for token in (
            '"4-way": "direction-one.png"',
            '"8-way": "direction-two.png"',
            '"Switch": "setting-switch.png"',
            '"PC": "setting-pc.png"',
            '"HD": "motor-hd.png"',
            '"Haptic": "motor-three.png"',
            '"Rotor": "motor-semicircle.png"',
            '"Off": "motor-one.png"',
            '"Level 3": "motor-four.png"',
            'self.ring_effect.currentTextChanged.connect(self._update_ring_effect_selection)',
        ):
            self.assertIn(token, source)

    def test_apply_all_marks_only_the_snapshot_actually_sent(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        group_action = source[source.index("    def _run_group_action("):source.index("    def _pending_groups(")]
        apply_all = source[source.index("    def apply_all_pending("):source.index("    def _ui_values(")]
        self.assertIn("snapshot=None", group_action)
        self.assertIn("snapshot = dict(snapshot)", group_action)
        self.assertIn('group["snapshot"]', apply_all)

    def test_inter_font_is_bundled_and_loaded(self):
        for filename in ("Inter-Regular.otf", "Inter-Medium.otf", "Inter-SemiBold.otf", "Inter-Bold.otf"):
            self.assertTrue((ROOT / "fonts" / filename).is_file(), filename)
        self.assertTrue((ROOT / "fonts" / "OFL.txt").is_file())
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('QFont("Inter", 10)', source)
        self.assertIn("--add-data \"fonts;fonts\"", (ROOT / "build_exe.bat").read_text(encoding="utf-8"))

    def test_sidebar_uses_icons_without_collapsed_letter_labels(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('button.setText("")', source)
        self.assertNotIn('button.setText(name[:1])', source)
        self.assertIn('self.setCursor(Qt.CursorShape.ArrowCursor)', source)

    def test_primary_button_theme_and_outline_refresh_are_complete(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("def setOutlineColor(self, background: str):", source)
        self.assertIn("def setButtonTheme(", source)
        self.assertIn("QConicalGradient", source)
        self.assertIn("class FrameLoopAnimation(QObject):", source)
        self.assertNotIn("QPropertyAnimation", source)
        self.assertIn('gradient.setColorAt(0.36, light_edge)', source)
        self.assertIn('gradient.setColorAt(0.70, dark_edge)', source)
        self.assertIn('QPen(QBrush(gradient), 0.8)', source)
        self.assertIn("luminance > 0.179", source)
        self.assertIn("button.setOutlineColor(c[\"outline\"])", source)
        self.assertIn("button.setButtonTheme(c[\"accent\"], c[\"accent2\"]", source)

    def test_active_selection_markers_and_current_ring_colours_are_persistent(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('label = f"● {self._caption}" if selected else self._caption', source)
        self.assertIn('self.caption.setProperty("selected", selected)', source)
        self.assertIn('QLabel#selectionCaption[selected="true"]', source)
        self.assertIn("def _refresh_ring_preview(self, side: str):", source)
        self.assertIn("self._refresh_ring_previews()", source)
        self.assertIn('self._current_ring_color(ring_side).color()', source)
        self.assertIn('self.ring_preview_labels[side].setText', source)
        self.assertIn('"4-way": "direction-one.png"', source)
        self.assertIn('"8-way": "direction-two.png"', source)

    def test_motor_selector_order_matches_the_visual_sequence(self):
        source = (ROOT / "gulikit_core.py").read_text(encoding="utf-8")
        motor_modes = source[source.index("MOTOR_MODES:"):source.index("MOTOR_LEVELS:")]
        motor_levels = source[source.index("MOTOR_LEVELS:"):source.index("STICK_SENSITIVITY:")]
        self.assertLess(motor_modes.index('"HD"'), motor_modes.index('"Rotor"'))
        self.assertLess(motor_modes.index('"Rotor"'), motor_modes.index('"Haptic"'))
        expected_levels = ['"Off"', '"Level 1"', '"Level 2"', '"Level 3"']
        positions = [motor_levels.index(value) for value in expected_levels]
        self.assertEqual(positions, sorted(positions))

    def test_pending_changes_are_tracked_and_can_be_applied_together(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        for token in (
            'self.settings.get("applied_ui", {})',
            'def _pending_groups(self):',
            'def _refresh_pending_state(self):',
            'def show_pending_changes(self):',
            'def apply_all_pending(self):',
            'group["snapshot"]',
            'self.settings["applied_ui"] = dict',
            'self.pending_button.clicked.connect(self.show_pending_changes)',
        ):
            self.assertIn(token, source)

    def test_stick_sensitivity_ring_uses_selected_controller_colour(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('def setRingColor(self, value: str):', source)
        self.assertIn('controls["preview"].setRingColor(color.color())', source)
        self.assertIn('controls["preview"].setProgress(float(percent.replace("%", "")) / 100.0)', source)

    def test_theme_button_contrast_and_neutral_surfaces(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('white_contrast = 1.05 / (luminance + 0.05)', source)
        self.assertIn('black_contrast = (luminance + 0.05) / 0.05', source)
        self.assertIn('colors["buttonText"] = contrast_text(colors["accent"])', source)

    def test_python_scripts_contain_no_comments_or_docstrings(self):
        import io
        import tokenize
        files = [ROOT / "main.py", ROOT / "gulikit_core.py", ROOT / "audio_utils.py", ROOT / "prepare_sounds.py", *sorted((ROOT / "tests").glob("*.py"))]
        for path in files:
            source = path.read_text(encoding="utf-8")
            comment_tokens = [token for token in tokenize.generate_tokens(io.StringIO(source).readline)
                              if token.type == tokenize.COMMENT]
            self.assertEqual([], comment_tokens, path.name)
            tree = ast.parse(source)
            nodes = [tree]
            while nodes:
                node = nodes.pop()
                nodes.extend(ast.iter_child_nodes(node))
                body = getattr(node, "body", None)
                if isinstance(body, list) and body:
                    first = body[0]
                    if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                            and isinstance(first.value.value, str)):
                        self.fail(f"Docstring remains in {path.name} at line {first.lineno}")

    def test_github_release_metadata_and_ignore_rules(self):
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertTrue((ROOT / "ASSET_CREDITS.md").is_file())
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for value in (".venv/", "__pycache__/", "dist/", "build/", "*.log", "*.zip", "*.7z",
                      "settings.json", ".env", ".env.*", "captures/", "private/"):
            self.assertIn(value, ignore)
        credits = (ROOT / "ASSET_CREDITS.md").read_text(encoding="utf-8")
        self.assertIn("publicly accessible", credits)
        self.assertIn("remain the property of GuliKit", credits)
        project_license = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", project_license)
        self.assertIn("Permission is hereby granted", project_license)
        self.assertNotIn("publicly accessible", project_license)
        self.assertNotIn("not relicensed", project_license)

    def test_dpad_artwork_uses_matching_square_canvas_dimensions(self):
        dimensions = {}
        for name in ("direction-one.png", "direction-two.png"):
            data = (ROOT / "assets" / name).read_bytes()
            self.assertEqual(b"\x89PNG\r\n\x1a\n", data[:8])
            dimensions[name] = struct.unpack(">II", data[16:24])
        self.assertEqual((834, 834), dimensions["direction-one.png"])
        self.assertEqual(dimensions["direction-two.png"], dimensions["direction-one.png"])

    def test_startup_page_and_window_transitions_are_implemented(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        for token in (
            "class StartupSplash(QWidget):",
            "class PageTransitionOverlay(QWidget):",
            "def _advance(self):",
            "def _animate_page_transition(",
            "def animate_minimize(self):",
            "def animate_close(self):",
            "def open_window(self):",
            "def center_on_screen(self):",
            "self.move(available.center() - QPoint(self.width() // 2, self.height() // 2))",
            "splash.play_audio(\"open\")",
            "self.play_audio(\"flow\")",
            "splash.finished.connect(lambda: _finish_splash(splash, window))",
        ):
            self.assertIn(token, source)
        self.assertIn('window.ensurePolished()', source)
        self.assertIn('window.center_on_screen()\n    splash = StartupSplash(window.geometry(), audio_enabled=bool(window.settings.get("sound_enabled", True)))', source)
        self.assertNotIn("Preparing your workspace", source)
        self.assertNotIn("_progress = min(0.88", source)

    def test_audio_uses_requested_pixabay_assets(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QSoundEffect", source)
        self.assertIn('("click", "ui_toggle_on.wav", 0.20, 2)', source)
        self.assertIn('("toggle", "ui_toggle_on.wav", 0.20, 2)', source)
        self.assertNotIn("ui_click_wooden", source)
        self.assertIn('("select", "ui_select.wav", 0.15, 3)', source)
        self.assertIn('combo.activated.connect(lambda _index, self=self: self.play_sound("select"))', source)
        self.assertIn('self._sound_rate_limiter.allow(name)', source)
        self.assertIn('effect.isLoaded() and not effect.isPlaying()', source)
        play_sound_section = source.split('    def play_sound(self, name: str):', 1)[1].split('    def toggle_sound', 1)[0]
        self.assertNotIn('player.stop()', play_sound_section)
        for name in ("splash_open.mp3", "splash_flow.mp3", "ui_toggle_on.mp3",
                     "ui_toggle_on.wav", "ui_select.wav"):
            self.assertTrue((ROOT / "assets" / "sounds" / name).is_file(), name)
        self.assertIn('event.type() == QEvent.Type.Wheel', source)
        credits = (ROOT / "ASSET_CREDITS.md").read_text(encoding="utf-8")
        for value in (
            "film-special-effects-menu-open-sound-effect-432999",
            "film-special-effects-ui-toggle-switch-on-634794",
            "film-special-effects-soft-transition-338894",
            "clicking-interface-select-201946",
            "DRAGON-STUDIO", "Aviana_Phoenix", "Chisper", "amaze98",
        ):
            self.assertIn(value, credits)

    def test_public_repository_omits_maintainer_only_files(self):
        for name in ("PUBLISHING.md", "SOUND_SOURCES.md", "CHANGELOG.md", "download_sounds.py", "DOWNLOAD_SOUNDS.bat"):
            self.assertFalse((ROOT / name).exists(), name)
        self.assertTrue((ROOT / "README.md").is_file())
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertTrue((ROOT / "ASSET_CREDITS.md").is_file())
        self.assertTrue((ROOT / "CONTRIBUTING.md").is_file())
        self.assertTrue((ROOT / "SECURITY.md").is_file())

    def test_theme_transition_crossfades_a_previous_surface_snapshot(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        overlay = source[source.index("class ThemeTransitionOverlay(QWidget):"):source.index("class StickRingPreview(QLabel):")]
        self.assertIn("self._snapshot = QPixmap(snapshot)", overlay)
        self.assertIn("firstPainted = Signal()", overlay)
        self.assertIn("painter.setOpacity(1.0 - self._progress)", overlay)
        self.assertIn("self.firstPainted.emit()", overlay)
        self.assertIn("painter.drawPixmap(0, -int(round(self._progress * 5.0)), self._snapshot)", overlay)
        transition = source[source.index("    def _animate_theme_change(self):"):source.index("    def set_theme_preset(self, name: str):")]
        self.assertIn("snapshot = surface.grab()", transition)
        self.assertIn("self._apply_theme()", transition)
        self.assertIn("ThemeTransitionOverlay(snapshot, surface)", transition)
        self.assertIn("overlay.firstPainted.connect(lambda: QTimer.singleShot(0, apply_theme_and_animate))", transition)
        apply_callback = transition[transition.index("def apply_theme_and_animate():"):]
        self.assertIn("overlay.show()", transition)
        self.assertIn("self._apply_theme()", apply_callback)
        self.assertIn("overlay.firstPainted.connect", transition)
        self.assertIn("FrameProgressAnimation(410, overlay.setProgress, self, \"out_quint\")", transition)
        self.assertNotIn("painter.fillRect(self.rect(), self._tint)", overlay)

    def test_transition_clock_tracks_display_refresh_with_precise_timing(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        scheduler = source[source.index("def display_refresh_rate("):source.index("class FunctionThread(QThread):")]
        self.assertIn("screen.refreshRate()", scheduler)
        self.assertIn("frame_interval_for", scheduler)
        self.assertIn("class AnimationClock(QObject):", scheduler)
        self.assertIn("Qt.TimerType.PreciseTimer", scheduler)
        self.assertIn("QElapsedTimer()", source)
        self.assertIn("self._clock.elapsed()", source)
        self.assertIn("clock.register(self, self._refresh_rate, self.parent())", source)
        self.assertIn("self._active = set()", scheduler)
        self.assertIn("QEvent.Type.UpdateRequest", scheduler)
        self.assertIn("self._window.requestUpdate()", scheduler)
        self.assertIn("self._fallback_timer.setInterval(frame_interval_for(self._refresh_rate, self._frame_index))", scheduler)
        self.assertIn("FrameProgressAnimation(320, overlay.setProgress, self, \"out_quint\")", source)

    def test_windows_taskbar_app_identity_and_icon_are_set_before_widgets(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        main_block = source[source.index("def set_windows_app_user_model_id():"):source.index('if __name__ == "__main__":')]
        self.assertIn("SetCurrentProcessExplicitAppUserModelID", main_block)
        self.assertLess(main_block.index("set_windows_app_user_model_id()"), main_block.index("QApplication(sys.argv)"))
        self.assertIn('app.setWindowIcon(QIcon(str(asset_file("app_icon.ico"))))', main_block)
        self.assertIn('self.setWindowIcon(QIcon(str(asset_file("app_icon.ico"))))', source)

    def test_page_transitions_use_one_outgoing_frame_and_no_region_redraws(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("QGraphicsOpacityEffect", source)
        self.assertNotIn("QGraphicsColorizeEffect", source)
        self.assertNotIn("setGraphicsEffect", source)
        self.assertIn("class PageTransitionOverlay(QWidget):", source)
        page_overlay = source[source.index("class PageTransitionOverlay(QWidget):"):source.index("class ThemeTransitionOverlay(QWidget):")]
        self.assertIn("self._frame = QPixmap()", page_overlay)
        self.assertIn("self._incoming = QPixmap()", page_overlay)
        self.assertIn("self._out_deep = self._blur_pixmap(self._frame, 0.09)", page_overlay)
        self.assertIn("self._in_deep = self._blur_pixmap(self._incoming, 0.09)", page_overlay)
        self.assertIn("painter.fillRect(self.rect(), self._bg)", page_overlay)
        self.assertNotIn("painter.scale(", page_overlay)
        self.assertNotIn("_regions", page_overlay)
        self.assertNotIn("setClipRect", page_overlay)
        transition = source[source.index("    def _animate_page_transition("):source.index("    def show_page(self, name: str):")]
        self.assertIn("FrameProgressAnimation(320, overlay.setProgress, self, \"out_quint\")", transition)
        self.assertIn('"out_quint"', transition)
        self.assertIn("self._page_transition_overlay = PageTransitionOverlay(center, self.stack)", source)
        self.assertNotIn("def _page_transition_regions", source)
        ring_block = source[source.index("class TintPreviewLabel(QLabel):"):source.index("class PageTransitionOverlay(QWidget):")]
        self.assertIn("QImage(str(asset_file(filename)))", ring_block)
        self.assertIn("QFrame.Shape.NoFrame", ring_block)
        self.assertIn("self.setAutoFillBackground(False)", ring_block)
        self.assertNotIn("def paintEvent", ring_block)
        self.assertNotIn("WA_TranslucentBackground", ring_block)
        self.assertNotIn("QGraphics", ring_block)

    def test_window_controls_use_one_top_level_opacity_animation(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        window_block = source[source.index("    def _start_window_opacity_animation(self,"):source.index("    def _tray_activated(self, reason):")]
        self.assertIn("FrameProgressAnimation(", window_block)
        self.assertIn("self.setWindowOpacity(start + (end - start) * progress)", window_block)
        self.assertIn("self.showMinimized()", window_block)
        self.assertIn("self.hide()", window_block)
        minimize_block = window_block[window_block.index("    def animate_minimize(self):"):window_block.index("    def animate_close(self):")]
        close_block = window_block[window_block.index("    def animate_close(self):"):window_block.index("    def center_on_screen(self):")]
        self.assertNotIn("setGeometry(", minimize_block)
        self.assertNotIn("setGeometry(", close_block)
        self.assertNotIn("QGraphics", window_block)

    def test_topbar_action_buttons_are_square_and_fill_the_titlebar(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("self.sound_button.setFixedSize(58, 58)", source)
        self.assertIn("self.theme_button.setFixedSize(58, 58)", source)
        self.assertIn("button.setFixedSize(58, 58)", source)
        self.assertIn("QPushButton#topAction", source)
        self.assertNotIn("QToolButton#topAction", source)
        self.assertIn("border-radius: 0px; padding: 0px;", source)
        self.assertIn("min-height: 58px; max-height: 58px", source)

    def test_user_created_custom_themes_are_removed(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("CustomThemeDialog", source)
        self.assertNotIn('"Custom")', source)
        self.assertIn('"Custom": "Onyx"', source)
        self.assertIn('self.settings.pop(custom_key, None)', source)
        self.assertIn('self.theme_preset.addItems(["Onyx", "Alloy", "Ivory", "Dune"])', source)
        theme_block = source[source.index("    def set_theme_preset(self, name: str):"):source.index("    def toggle_theme(self):")]
        self.assertIn('("Onyx", "Alloy", "Ivory", "Dune")', theme_block)

    def test_primary_button_outlines_pause_when_their_tab_is_hidden(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        button_block = source[source.index("class AnimatedButton(QPushButton):"):source.index("class ColorButton(QPushButton):")]
        self.assertIn("def _ensure_outline_animation(self):", button_block)
        self.assertIn("def setOutlineAnimationActive(self, active: bool):", button_block)
        self.assertIn("def hideEvent(self, event):", button_block)
        self.assertIn("def showEvent(self, event):", button_block)
        self.assertIn("self._outline_animation.stop()", button_block)
        self.assertIn("animated_button.setOutlineAnimationActive(animated_button.isVisible())", source)
        self.assertIn("QPen(QBrush(gradient), 0.8)", source)
        self.assertIn("FrameLoopAnimation(6400, self.setOutlinePhase, self)", button_block)

    def test_stick_ring_preview_caches_scaled_art(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        ring_block = source[source.index("class StickRingPreview(QLabel):"):source.index("class TitleBar(QFrame):")]
        self.assertIn("self._display_pixmap = self._pixmap.scaled", ring_block)
        self.assertIn("painter.drawPixmap(image_x, image_y, self._display_pixmap)", ring_block)
        self.assertNotIn("pix = self._pixmap.scaled", ring_block)

    def test_outer_ring_art_is_used_for_ring_and_stick_previews(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(source.count('"ouer-ring-five.png"'), 2)

if __name__ == "__main__":
    unittest.main()
