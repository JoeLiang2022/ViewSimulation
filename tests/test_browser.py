"""
Browser acceptance tests for ViewSimulation project.

Tests the main UI functionality using Playwright in headless Chromium.
Verifies that:
- The page loads without JavaScript errors
- Main UI elements are present and visible
- Floor slider updates the display correctly
"""

import unittest
import subprocess
import time
import socket
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, Page


def find_free_port():
    """Find a free TCP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        s.listen(1)
        port = s.getsockname()[1]
    return port


def wait_for_server(url, timeout=10):
    """Poll server URL until it responds with 200, or timeout."""
    import urllib.request
    import urllib.error
    start = time.time()
    while time.time() - start < timeout:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.2)
    return False


class BrowserTestCase(unittest.TestCase):
    """Base test case that manages HTTP server and browser lifecycle."""
    
    server_process = None
    playwright = None
    browser = None
    port = None
    base_url = None
    
    @classmethod
    def setUpClass(cls):
        """Start HTTP server and launch browser once for all tests."""
        # Find project root (where index.html is)
        repo_root = Path(__file__).parent.parent.resolve()

        # Start HTTP server on random free port
        cls.port = find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        cls.server_process = subprocess.Popen(
            [sys.executable, '-m', 'http.server', str(cls.port), '--directory', str(repo_root)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=repo_root
        )

        # Wait for server to be ready. Give it extra budget on slow
        # self-hosted runners (WSL / shared Docker hosts).
        if not wait_for_server(cls.base_url, timeout=30):
            cls.server_process.terminate()
            cls.server_process.wait()
            raise RuntimeError(f"HTTP server failed to start on port {cls.port}")

        # Launch Playwright browser. --no-sandbox is required when
        # running as root inside the container used by Home123 runners.
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            headless=True,
            args=[
                '--use-gl=swiftshader',   # Software WebGL for CI
                '--no-sandbox',           # root in container
                '--disable-dev-shm-usage',  # /dev/shm is small in CI
            ],
        )
    
    @classmethod
    def tearDownClass(cls):
        """Shut down browser and server."""
        if cls.browser:
            cls.browser.close()
        if cls.playwright:
            cls.playwright.stop()
        if cls.server_process:
            cls.server_process.terminate()
            cls.server_process.wait(timeout=5)
    
    def setUp(self):
        """Create a new page for each test."""
        self.page = self.browser.new_page()
        self.js_errors = []
        self.page_errors = []
        
        # Set up error listeners
        self.page.on('pageerror', lambda exc: self.page_errors.append(str(exc)))
        self.page.on('console', self._handle_console)
    
    def tearDown(self):
        """Close the page after each test."""
        if self.page:
            self.page.close()
    
    def _handle_console(self, msg):
        """Filter and collect console errors."""
        if msg.type == 'error':
            text = msg.text
            # Whitelist: ignore favicon, network errors, and Leaflet CSS warnings
            if any(pattern in text.lower() for pattern in ['favicon', 'net::err', 'leaflet']):
                return
            self.js_errors.append(text)


class ViewSimulationTests(BrowserTestCase):
    """Test suite for main ViewSimulation functionality."""
    
    def test_index_loads_without_js_errors(self):
        """Verify index.html loads and runs without JavaScript errors."""
        # Navigate to index. Use 'domcontentloaded' so slow external CDN
        # resources (three.js / leaflet) do not stall the navigation on
        # CI hosts with tight network budgets (e.g. WSL / corporate proxy).
        self.page.goto(self.base_url + '/', wait_until='domcontentloaded', timeout=30000)

        # Wait for main scene canvas to be attached in the DOM. The canvas
        # is declared directly in index.html so 'attached' is sufficient and
        # avoids flaky visibility races on slow CI runners.
        self.page.wait_for_selector('#scene', state='attached', timeout=30000)

        # Give time for Three.js CDN to load and initialize
        time.sleep(2)

        # Check for page errors (exceptions)
        if self.page_errors:
            self.fail(f"Page errors detected:\n" + "\n".join(self.page_errors))

        # Check for console errors (filtered)
        if self.js_errors:
            self.fail(f"Console errors detected:\n" + "\n".join(self.js_errors))
    
    def test_main_ui_elements_visible(self):
        """Verify all main UI elements are present and visible."""
        self.page.goto(self.base_url + '/', wait_until='domcontentloaded', timeout=30000)

        # List of critical selectors that must exist and be visible
        critical_elements = [
            '#scene',      # Main 3D canvas
            '#panel',      # Control panel
            '#floor',      # Floor slider
            '#flN',        # Floor number display
            '#htV',        # Height value display
            '#bXsec'       # Cross-section button
        ]

        # Wait for DOM to settle before probing visibility
        self.page.wait_for_selector('#scene', state='attached', timeout=30000)

        for selector in critical_elements:
            locator = self.page.locator(selector)
            # Check element exists
            self.assertTrue(
                locator.count() > 0,
                f"Element {selector} not found in DOM"
            )
            # Check element is visible
            self.assertTrue(
                locator.is_visible(),
                f"Element {selector} exists but is not visible"
            )
    
    def test_floor_slider_updates_display(self):
        """Verify floor slider updates the floor number display."""
        self.page.goto(self.base_url + '/', wait_until='domcontentloaded', timeout=30000)

        # Wait for scene canvas to be ready (attached in DOM is enough)
        self.page.wait_for_selector('#scene', state='attached', timeout=30000)

        # Wait a moment for JavaScript to initialize
        time.sleep(1)
        
        # Get initial floor number
        initial_floor = self.page.locator('#flN').text_content()
        
        # Change floor slider to 50
        floor_slider = self.page.locator('#floor')
        floor_slider.fill('50')
        floor_slider.dispatch_event('input')
        
        # Wait for floor display to update
        try:
            self.page.wait_for_function(
                """document.querySelector('#flN').textContent === '50'""",
                timeout=5000
            )
        except Exception:
            actual = self.page.locator('#flN').text_content()
            self.fail(f"Floor display did not update to '50', got '{actual}'")
        
        # Verify the update
        updated_floor = self.page.locator('#flN').text_content()
        self.assertEqual(updated_floor, '50', "Floor number display should show '50'")
    
    def test_all_core_js_modules_accessible(self):
        """Verify core JavaScript modules can be fetched (safety net)."""
        self.page.goto(self.base_url + '/', wait_until='domcontentloaded', timeout=30000)

        core_modules = [
            '/js/main.js',
            '/js/constants.js',
            '/js/scene.js',
            '/js/visibility.js',
            '/js/terrain.js'
        ]
        
        for module_path in core_modules:
            response = self.page.request.get(self.base_url + module_path)
            self.assertEqual(
                response.status, 200,
                f"Core module {module_path} returned status {response.status}"
            )


class CdnDegradedTests(BrowserTestCase):
    """測試當 Three.js CDN 無法使用時的降級行為
    
    這個測試類別是 R2 的回歸測試：確保樓層顯示更新不依賴 Three.js 載入。
    修正前：CDN 超時導致 floorSlider event listener 從未綁定，#flN 永遠是 23
    修正後：在 waitForDependencies 之前就綁定最小 handler，UI 正常更新
    """
    
    def test_floor_display_updates_when_three_cdn_blocked(self):
        """測試：即使 Three.js CDN 被攔截，樓層顯示仍能正常更新
        
        回歸測試 (R2)：重現 WSL runner 上 CDN 超時導致 UI 無法更新的問題。
        此測試必須在修正前失敗、修正後通過。
        """
        
        def route_handler(route):
            url = route.request.url
            # 攔截所有 Three.js CDN 請求
            if ('cdnjs.cloudflare.com' in url and 'three' in url) or \
               ('unpkg.com' in url and 'three' in url):
                route.abort()
            else:
                route.continue_()
        
        # 在導航前設定路由攔截
        self.page.route('**/*', route_handler)
        
        # 導航到首頁
        self.page.goto(self.base_url + '/', wait_until='domcontentloaded', timeout=30000)
        
        # 等待 floor slider 出現
        self.page.wait_for_selector('#floor', state='attached', timeout=30000)
        
        # 等待 #flN 元素出現
        self.page.wait_for_selector('#flN', state='attached', timeout=30000)
        
        # 填入值 50 並觸發 input 事件
        self.page.fill('#floor', '50')
        self.page.dispatch_event('#floor', 'input')
        
        # 等待 #flN 顯示更新為 '50'（如果 CDN 被攔截導致事件未綁定，此處會 timeout）
        try:
            self.page.wait_for_function(
                "document.querySelector('#flN').textContent === '50'",
                timeout=10000
            )
        except Exception:
            actual = self.page.locator('#flN').text_content()
            self.fail(
                f"Floor display did not update to '50' when Three.js CDN was blocked; got '{actual}'"
            )
        
        # 驗證顯示值應該是 '50'
        actual_text = self.page.locator('#flN').text_content()
        self.assertEqual(actual_text, '50', 
                        f"Expected floor display to be '50', got '{actual_text}'")


if __name__ == '__main__':
    unittest.main()
