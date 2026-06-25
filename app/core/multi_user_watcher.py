#!/usr/bin/env python3
"""
Multi-User Dashboard Watcher
Handles multiple user credentials and runs them concurrently with persistent browser sessions
"""

import asyncio
import json
import os
import sys
import subprocess
import logging
import time
from datetime import datetime
from playwright.async_api import async_playwright, Error as PlaywrightError
from PIL import Image
from io import BytesIO
import base64
from ..ocr.engine import ocr_image_google_vision
from ..api.data_poster import post_data
from ..utils.image_utils import is_too_small_for_ocr, prepare_image_for_ocr

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Browser configuration
BROWSER_CONFIG = {
    'viewport': {'width': 1920, 'height': 1080},
    'device_scale_factor': 2,
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
    'args': [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--disable-gpu',
        '--disable-software-rasterizer',
        '--disable-blink-features=AutomationControlled',
        '--disable-web-security',
        '--disable-features=VizDisplayCompositor'
    ]
}

class MultiUserWatcher:
    def __init__(self, config_file="app/config/users.json"):
        self.config_file = config_file
        self.config = self.load_config()
        self.active_tasks = []
        self.user_data_dir = "user_data"  # Base directory for user profiles
        
        # Ensure user data directory exists
        if not os.path.exists(self.user_data_dir):
            os.makedirs(self.user_data_dir)
    
    def load_config(self):
        """Load configuration from JSON file"""
        try:
            with open(self.config_file, 'r') as f:
                config = json.load(f)
            logger.info(f"✅ Loaded configuration for {len(config['users'])} users")
            return config
        except FileNotFoundError:
            logger.error(f"❌ Configuration file {self.config_file} not found")
            raise
        except json.JSONDecodeError as e:
            logger.error(f"❌ Invalid JSON in configuration file: {e}")
            raise
    
    def get_user_data_dir(self, user_index):
        """Get the persistent user data directory for a specific user"""
        user_dir = os.path.join(self.user_data_dir, f"user_{user_index}")
        if not os.path.exists(user_dir):
            os.makedirs(user_dir)
        return user_dir

    def install_playwright_chromium(self):
        """Install Playwright Chromium using the current Python interpreter."""
        logger.info("🔧 Installing Playwright Chromium browser")
        try:
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
            logger.info("✅ Playwright Chromium installed successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"❌ Failed to install Playwright Chromium: {e}")
            raise

    async def ensure_playwright_browsers(self):
        """Ensure that Playwright Chromium is installed and ready to launch."""
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                await browser.close()
        except PlaywrightError as e:
            error_message = str(e)
            if "Executable doesn't exist" in error_message or "browser executable" in error_message:
                logger.warning("⚠️ Playwright Chromium browser is not installed or was removed")
                await asyncio.to_thread(self.install_playwright_chromium)
            else:
                raise

    async def first_ready_locator(self, page, selectors, timeout=15000, visible=True):
        """Return the first locator that exists and is ready for interaction."""
        last_error = None
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                await locator.wait_for(
                    state="visible" if visible else "attached",
                    timeout=timeout
                )
                return locator, selector
            except Exception as e:
                last_error = e
        raise RuntimeError(f"No matching selector found from {selectors}: {last_error}")

    async def page_has_login_form(self, page):
        """Detect whether the current page is showing a login form."""
        selectors = self.config['dashboard']['selectors']
        login_form_selectors = [
            selectors.get('password', 'input[type="password"]'),
            'input[type="password"]',
            'input[name*="password" i]',
        ]

        for selector in login_form_selectors:
            try:
                locator = page.locator(selector)
                if await locator.count() > 0 and await locator.first.is_visible():
                    return True
            except Exception:
                continue
        return False

    async def login_user(self, page, user):
        """Login with specific user credentials."""
        try:
            logger.info(f"Logging in user: {user['name']} ({user['username']})")
            dashboard_config = self.config['dashboard']
            selectors = dashboard_config['selectors']

            await page.goto(dashboard_config['login_url'], wait_until='domcontentloaded', timeout=0)
            await page.wait_for_load_state('domcontentloaded', timeout=0)
            await asyncio.sleep(2)

            if "login" not in page.url.lower() and not await self.page_has_login_form(page):
                logger.info(f"{user['name']} already appears to be logged in: {page.url}")
                return True

            username_selectors = [
                selectors.get('username', ''),
                'input[type="email"]',
                'input[name*="email" i]',
                'input[name*="user" i]',
                'input[placeholder*="email" i]',
                'input[placeholder*="account" i]',
                'input[type="text"]',
            ]
            password_selectors = [
                selectors.get('password', ''),
                'input[type="password"]',
                'input[name*="password" i]',
                'input[placeholder*="password" i]',
            ]
            login_button_selectors = [
                selectors.get('login_button', ''),
                'button[type="submit"]',
                'input[type="submit"]',
                'button:has-text("Log in")',
                'button:has-text("Login")',
                'button:has-text("Sign in")',
                'button:has-text("Sign In")',
                '.btn-login',
            ]

            username_selectors = [selector for selector in username_selectors if selector]
            password_selectors = [selector for selector in password_selectors if selector]
            login_button_selectors = [selector for selector in login_button_selectors if selector]

            username_locator, username_selector = await self.first_ready_locator(page, username_selectors)
            await username_locator.fill(user['username'])
            logger.info(f"Filled username using selector: {username_selector}")

            password_locator, password_selector = await self.first_ready_locator(page, password_selectors)
            await password_locator.fill(user['password'])
            logger.info(f"Filled password using selector: {password_selector}")

            login_button, login_button_selector = await self.first_ready_locator(page, login_button_selectors)
            logger.info(f"Clicking login button using selector: {login_button_selector}")

            await login_button.click()
            try:
                await page.wait_for_load_state('domcontentloaded', timeout=30000)
            except Exception:
                logger.debug("No navigation event after login click; checking page state")
            await asyncio.sleep(5)

            for _ in range(12):
                if "login" not in page.url.lower() and not await self.page_has_login_form(page):
                    logger.info(f"Login successful for {user['name']}, URL: {page.url}")
                    return True
                await asyncio.sleep(2)

            logger.error(f"Login failed for {user['name']}, still on login page: {page.url}")
            return False

        except Exception as e:
            logger.error(f"Login error for {user['name']}: {e}")
            return False
    
    async def focus_working_page(self, context, preferred_page=None):
        """Close blank tabs and bring the login/dashboard/live tab to the front."""
        await asyncio.sleep(1)

        pages = [page for page in context.pages if not page.is_closed()]
        target_page = preferred_page if preferred_page and not preferred_page.is_closed() else None

        for page in pages:
            url = page.url.lower()
            if (
                "panel.clevguard.org" in url
                or "account.clevguard.org" in url
                or "monivisor" in url
            ):
                target_page = page
                break

        if target_page is None:
            target_page = pages[0] if pages else await context.new_page()

        for page in list(context.pages):
            if page == target_page or page.is_closed():
                continue
            if page.url == "about:blank":
                await page.close()

        await target_page.bring_to_front()
        return target_page

    async def wait_for_canvas_with_retry(self, page, max_retries=3, timeout=0):
        """Wait for canvas/video element with retry logic (no timeout limit for testing)"""
        canvas_selector = self.config['dashboard']['selectors']['canvas']
        for attempt in range(max_retries):
            try:
                logger.info(f"Waiting for video element (attempt {attempt + 1}/{max_retries})")
                await page.wait_for_selector(canvas_selector, state="visible", timeout=timeout)
                return True
            except Exception as e:
                if attempt < max_retries - 1:
                    logger.warning(f"Video element not found, retrying... ({e})")
                    await asyncio.sleep(10)  # Wait longer before retry
                else:
                    logger.warning(f"Video element not visible after {max_retries} attempts: {e}, continuing anyway...")
                    return False

    async def hide_live_view_dialogs(self, page):
        """Hide onboarding/dialog overlays that can block live view controls."""
        dialog_selectors = [
            '.dialog-content',
            '.mask.global-guide-dialog',
            '.dialog.guide-first'
        ]

        for dialog_selector in dialog_selectors:
            try:
                dialog = page.locator(dialog_selector)
                dialog_count = await dialog.count()
                if dialog_count > 0 and await dialog.first.is_visible():
                    logger.info(f"Hiding live view dialog: {dialog_selector}")
                    await page.evaluate(
                        """
                        (selector) => {
                            const dialog = document.querySelector(selector);
                            if (dialog) {
                                dialog.style.display = 'none';
                            }
                        }
                        """,
                        dialog_selector
                    )
            except Exception as dialog_error:
                logger.debug(f"Dialog check for {dialog_selector}: {dialog_error}")

    async def click_play_button_if_visible(self, page, user_context="", max_attempts=12, delay_seconds=5):
        """Click a visible live-view play button, trying configured and fallback selectors."""
        configured_selector = self.config['dashboard']['selectors'].get('play_button', '.play-btn')
        play_selectors = [
            configured_selector,
            'a.play-btn',
            '.pc-new-video-box .play-btn',
            'a[class*="play"]',
            '[aria-label*="click"]'
        ]

        # Preserve order while removing duplicates.
        seen = set()
        play_selectors = [selector for selector in play_selectors if not (selector in seen or seen.add(selector))]

        for attempt in range(max_attempts):
            await self.hide_live_view_dialogs(page)

            for selector in play_selectors:
                try:
                    play_button = page.locator(selector)
                    if await play_button.count() > 0 and await play_button.first.is_visible():
                        context = f" for {user_context}" if user_context else ""
                        logger.info(f"Clicking play button{context}: {selector}")
                        await play_button.first.click()
                        return True
                except Exception as click_error:
                    logger.debug(f"Play button check failed for {selector}: {click_error}")

            if attempt < max_attempts - 1 and delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

        return False

    async def inject_html2canvas(self, page):
        """Load html2canvas for DOM renderer capture; screenshot fallback still works if this fails."""
        try:
            await page.add_script_tag(url='https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js')
            await asyncio.sleep(1)
            return True
        except Exception as e:
            logger.warning(f"Could not load html2canvas: {e}, will use screenshot fallback")
            return False

    async def get_live_stream_status(self, page):
        """Inspect the live-view DOM for mid-playback buffering indicators."""
        canvas_selector = self.config['dashboard']['selectors']['canvas']
        play_button_selector = self.config['dashboard']['selectors'].get('play_button', '.play-btn')

        try:
            return await page.evaluate(
                """
                ({ canvasSelector, playButtonSelector }) => {
                    const isVisible = (el) => {
                        if (!el) return false;
                        const style = window.getComputedStyle(el);
                        const rect = el.getBoundingClientRect();
                        const opacity = Number.parseFloat(style.opacity || '1');
                        return style.display !== 'none'
                            && style.visibility !== 'hidden'
                            && opacity > 0.05
                            && rect.width > 0
                            && rect.height > 0;
                    };

                    const safeQuery = (selector, root = document) => {
                        try {
                            return root.querySelector(selector);
                        } catch (e) {
                            return null;
                        }
                    };

                    const safeQueryAll = (selector, root = document) => {
                        try {
                            return Array.from(root.querySelectorAll(selector));
                        } catch (e) {
                            return [];
                        }
                    };

                    const container = safeQuery(canvasSelector);
                    const playButton = safeQuery(playButtonSelector);
                    const scope = container || document;
                    const spinnerSelectors = [
                        '.loading',
                        '.loader',
                        '.spinner',
                        '.loading-spinner',
                        '.el-loading-mask',
                        '.el-loading-spinner',
                        '.ant-spin',
                        '.van-loading',
                        '[class*="loading"]',
                        '[class*="spinner"]',
                        '[class*="buffer"]'
                    ];

                    const visibleSpinner = spinnerSelectors.some((selector) =>
                        safeQueryAll(selector, scope).some(isVisible)
                    );

                    const classBasedSpinner = safeQueryAll('*', scope).some((el) => {
                        const className = typeof el.className === 'string' ? el.className : '';
                        return /(loading|spinner|buffer)/i.test(className) && isVisible(el);
                    });

                    const videos = safeQueryAll('video');
                    const videoWaiting = videos.some((video) =>
                        !video.paused
                            && !video.ended
                            && video.readyState < HTMLMediaElement.HAVE_FUTURE_DATA
                    );

                    const text = ((container && container.innerText) || '').toLowerCase();
                    const bufferingText = /(buffering|loading|connecting|reconnecting)/i.test(text);

                    return {
                        containerVisible: isVisible(container),
                        playButtonVisible: isVisible(playButton),
                        bufferingVisible: visibleSpinner || classBasedSpinner || videoWaiting || bufferingText,
                        videoWaiting,
                        videoCount: videos.length
                    };
                }
                """,
                {
                    'canvasSelector': canvas_selector,
                    'playButtonSelector': play_button_selector
                }
            )
        except Exception as status_error:
            logger.debug(f"Live stream status check failed: {status_error}")
            return {
                'containerVisible': False,
                'playButtonVisible': False,
                'bufferingVisible': False,
                'videoWaiting': False,
                'videoCount': 0
            }

    async def recover_midplay_stream(self, page, user, reason):
        """Refresh and restart the stream after a stall that happened mid-playback."""
        logger.warning(f"{user['name']}: Mid-playback stream stalled ({reason}). Refreshing live view...")

        try:
            await page.reload(wait_until='domcontentloaded', timeout=0)
        except Exception as reload_error:
            logger.warning(f"{user['name']}: Reload failed ({reload_error}); navigating to live view URL")
            await page.goto(self.config['dashboard']['live_view_url'], wait_until='domcontentloaded', timeout=0)

        await asyncio.sleep(5)
        clicked = await self.click_play_button_if_visible(
            page,
            user_context=f"{user['name']} mid-playback recovery",
            max_attempts=12,
            delay_seconds=5
        )
        if clicked:
            logger.info(f"{user['name']}: Stream restarted after mid-playback recovery")
        else:
            logger.warning(f"{user['name']}: Play button was not found after mid-playback refresh")

        await asyncio.sleep(5)
        return clicked

    async def capture_and_process(self, page, user):
        """Capture canvas screenshots and process with OCR"""
        try:
            logger.info(f"📸 Starting capture process for {user['name']}")
            
            # Navigate to live view with retry (no timeout limit for testing)
            logger.info(f"🌐 Navigating to live view page (this may take time to load)...")
            await page.goto(self.config['dashboard']['live_view_url'], wait_until='domcontentloaded', timeout=0)
            logger.info("⏳ Waiting for page to fully load...")
            
            # Wait for play button to appear (this indicates page is fully loaded)
            play_button_selector = self.config['dashboard']['selectors'].get('play_button', '.play-btn')
            logger.info(f"⏳ Waiting for play button to appear: {play_button_selector}")
            logger.info("   (Play button indicates the page has fully loaded)")
            
            max_wait_attempts = 12  # Wait up to 6 minutes (12 × 30 seconds)
            play_button_found = False
            
            for attempt in range(max_wait_attempts):
                # Check for and hide dialog boxes if present
                dialog_selectors = [
                    '.dialog-content',
                    '.mask.global-guide-dialog',
                    '.dialog.guide-first'
                ]
                
                for dialog_selector in dialog_selectors:
                    try:
                        dialog = page.locator(dialog_selector)
                        dialog_count = await dialog.count()
                        if dialog_count > 0:
                            is_dialog_visible = await dialog.first.is_visible()
                            if is_dialog_visible:
                                logger.info(f"🔍 Dialog box found ({dialog_selector}), hiding it... (attempt {attempt + 1}/{max_wait_attempts})")
                                # Hide the dialog by setting display: none
                                await page.evaluate(f"""
                                    () => {{
                                        const dialog = document.querySelector('{dialog_selector}');
                                        if (dialog) {{
                                            dialog.style.display = 'none';
                                        }}
                                    }}
                                """)
                                logger.info(f"✅ Dialog box hidden ({dialog_selector})")
                    except Exception as dialog_error:
                        logger.debug(f"Dialog check for {dialog_selector}: {dialog_error}")
                
                # Wait a moment after checking/hiding all dialogs
                await asyncio.sleep(2)
                
                play_button = page.locator(play_button_selector)
                play_button_count = await play_button.count()
                
                if play_button_count > 0:
                    is_visible = await play_button.first.is_visible()
                    if is_visible:
                        logger.info(f"✅ Play button found and visible! (attempt {attempt + 1}/{max_wait_attempts})")
                        play_button_found = True
                        break
                    else:
                        logger.info(f"⏳ Play button found but not visible yet... (attempt {attempt + 1}/{max_wait_attempts})")
                else:
                    logger.info(f"⏳ Play button not found yet... (attempt {attempt + 1}/{max_wait_attempts})")
                
                if attempt < max_wait_attempts - 1:
                    logger.info(f"   Waiting 20 seconds before next check...")
                    await asyncio.sleep(20)
            
            # Click play button if found
            if play_button_found:
                try:
                    logger.info("🔘 Clicking play button...")
                    await play_button.first.click()
                    await asyncio.sleep(2)  # Wait for video/canvas to start
                    logger.info("✅ Play button clicked, video should be starting")
                except Exception as e:
                    logger.error(f"❌ Error clicking play button: {e}")
            else:
                logger.warning("⚠️ Play button not found after all attempts, trying alternative selectors...")
                # Try alternative selectors as fallback
                alt_selectors = [
                    'a.play-btn',
                    '.pc-new-video-box .play-btn',
                    'a[class*="play"]',
                    '[aria-label*="click"]'
                ]
                for alt_sel in alt_selectors:
                    try:
                        alt_button = page.locator(alt_sel)
                        alt_count = await alt_button.count()
                        if alt_count > 0:
                            logger.info(f"✅ Found play button with alternative selector: {alt_sel}")
                            await alt_button.first.click()
                            await asyncio.sleep(5)
                            logger.info("✅ Play button clicked")
                            break
                    except:
                        continue
            
            # Now wait for canvas element after play button is clicked
            canvas_selector = self.config['dashboard']['selectors']['canvas']
            logger.info(f"🔍 Waiting for canvas element: {canvas_selector}")
            await asyncio.sleep(5)  # Give time for canvas to appear after play button click

            # Create user-specific images directory
            user_images_dir = os.path.join(self.config['ocr']['images_dir'], user['id'])
            if not os.path.exists(user_images_dir):
                os.makedirs(user_images_dir)
            
            capture_count = 0
            max_captures = user.get('max_captures', 2000)
            interval = user.get('capture_interval', 5)
            
            # Find the element ONCE before entering the capture loop (with retries)
            canvas_selector = self.config['dashboard']['selectors']['canvas']
            element = page.locator(canvas_selector)
            element_found = False
            max_retries = 10
            for retry_attempt in range(max_retries):
                if await element.count() > 0 and await element.first.is_visible():
                    element_found = True
                    logger.info(f"✅ Canvas element (.pc-new-video-box) found and visible (attempt {retry_attempt + 1})")
                    break
                logger.info(f"⏳ Waiting for canvas element... (attempt {retry_attempt + 1}/{max_retries})")
                if retry_attempt < max_retries - 1:
                    await asyncio.sleep(15)
            
            if not element_found:
                logger.error("❌ Canvas element not found after all retries, aborting capture process")
                return
            
            # Inject html2canvas ONCE before the capture loop.
            await self.inject_html2canvas(page)
            
            logger.info(f"🔄 Starting capture loop for {user['name']} (max: {max_captures}, interval: {interval}s)")
            midplay_buffer_threshold = int(
                self.config.get('dashboard', {}).get('midplay_buffer_threshold_seconds', 15)
            )
            midplay_recovery_cooldown = int(
                self.config.get('dashboard', {}).get('midplay_recovery_cooldown_seconds', 45)
            )
            buffering_started_at = None
            last_midplay_recovery_at = 0
            
            while capture_count < max_captures:
                try:
                    cycle_start = time.perf_counter()
                    if capture_count > 0:
                        status = await self.get_live_stream_status(page)
                        now = time.monotonic()

                        if status.get('bufferingVisible'):
                            if buffering_started_at is None:
                                buffering_started_at = now
                                logger.warning(
                                    f"{user['name']}: Buffering detected after playback started; "
                                    f"waiting up to {midplay_buffer_threshold}s before recovery"
                                )
                            elif (
                                now - buffering_started_at >= midplay_buffer_threshold
                                and now - last_midplay_recovery_at >= midplay_recovery_cooldown
                            ):
                                reason = f"buffering for {now - buffering_started_at:.0f}s"
                                await self.recover_midplay_stream(page, user, reason)
                                await self.inject_html2canvas(page)
                                last_midplay_recovery_at = time.monotonic()
                                buffering_started_at = None
                                await asyncio.sleep(interval)
                                continue
                        else:
                            buffering_started_at = None

                        if (
                            status.get('playButtonVisible')
                            and now - last_midplay_recovery_at >= midplay_recovery_cooldown
                        ):
                            logger.warning(
                                f"{user['name']}: Play button became visible after playback started; clicking it"
                            )
                            if await self.click_play_button_if_visible(
                                page,
                                user_context=f"{user['name']} mid-playback resume",
                                max_attempts=1,
                                delay_seconds=0
                            ):
                                last_midplay_recovery_at = time.monotonic()
                                buffering_started_at = None
                                await asyncio.sleep(5)
                                continue

                    # Quick check: element should still be visible (no heavy retry per iteration)
                    element = page.locator(canvas_selector)
                    if await element.count() == 0 or not await element.first.is_visible():
                        logger.warning(f"⚠️ Canvas element not visible, waiting {interval}s before retry...")
                        await asyncio.sleep(interval)
                        continue
                    
                    # Capture the native canvas first; fall back to html2canvas for DOM-only renderers.
                    capture_result = None
                    try:
                        # html2canvas was injected before the loop - get element and convert to image
                        capture_result = await page.evaluate("""
                            async () => {
                                const container = document.getElementsByClassName('pc-new-video-box')[0];
                                if (!container) return null;

                                const canvasCandidates = container.tagName.toLowerCase() === 'canvas'
                                    ? [container]
                                    : Array.from(container.querySelectorAll('canvas'));
                                const canvases = canvasCandidates
                                    .filter((canvas) => canvas.width > 0 && canvas.height > 0)
                                    .sort((a, b) => (b.width * b.height) - (a.width * a.height));

                                if (canvases.length > 0) {
                                    try {
                                        const sourceCanvas = canvases[0];
                                        return {
                                            dataUrl: sourceCanvas.toDataURL('image/png'),
                                            method: 'native canvas',
                                            width: sourceCanvas.width,
                                            height: sourceCanvas.height
                                        };
                                    } catch(e) {
                                        console.error('native canvas capture error:', e);
                                    }
                                }
                                
                                // Use html2canvas to convert div to canvas
                                if (typeof html2canvas !== 'undefined') {
                                    try {
                                        const scale = Math.min(Math.max(window.devicePixelRatio || 1, 3), 4);
                                        const canvas = await html2canvas(container, {
                                            useCORS: true,
                                            allowTaint: true,
                                            scale,
                                            logging: false
                                        });
                                        return {
                                            dataUrl: canvas.toDataURL('image/png'),
                                            method: 'html2canvas',
                                            width: canvas.width,
                                            height: canvas.height
                                        };
                                    } catch(e) {
                                        console.error('html2canvas error:', e);
                                        return null;
                                    }
                                }
                                
                                return null;
                            }
                        """)
                        
                        if capture_result:
                            if isinstance(capture_result, dict):
                                canvas_data_url = capture_result.get('dataUrl')
                                capture_method = capture_result.get('method', 'capture')
                                capture_width = capture_result.get('width')
                                capture_height = capture_result.get('height')
                            else:
                                canvas_data_url = capture_result
                                capture_method = 'capture'
                                capture_width = None
                                capture_height = None

                            # Decode base64 image data
                            base64_data = canvas_data_url.split(',')[1]
                            image_data = base64.b64decode(base64_data)
                            image = Image.open(BytesIO(image_data))
                            logger.info(
                                f"Captured element using {capture_method} "
                                f"({capture_width}x{capture_height})"
                            )
                        else:
                            # Fall back to screenshot if html2canvas failed
                            logger.info(f"⚠️ html2canvas conversion failed, using screenshot fallback")
                            screenshot_bytes = await element.screenshot(type='png')
                            image = Image.open(BytesIO(screenshot_bytes))
                            
                    except Exception as capture_error:
                        # Fall back to screenshot on any error
                        logger.warning(f"⚠️ toDataURL capture failed ({capture_error}), using screenshot fallback")
                        screenshot_bytes = await element.screenshot(type='png')
                        image = Image.open(BytesIO(screenshot_bytes))
                    
                    raw_width, raw_height = image.size
                    if is_too_small_for_ocr(image):
                        logger.warning(
                            f"Skipping tiny capture for {user['name']}: {raw_width}x{raw_height}. "
                            "This is usually a placeholder/thumbnail, not the live screen."
                        )
                        await asyncio.sleep(interval)
                        continue

                    image = prepare_image_for_ocr(image)
                    if image.size != (raw_width, raw_height):
                        logger.info(
                            f"Enhanced capture for OCR: {raw_width}x{raw_height} -> "
                            f"{image.width}x{image.height}"
                        )

                    # Save with timestamp and user ID
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    filename = f"canvas_capture_{user['id']}_{timestamp}.png"
                    save_path = os.path.join(user_images_dir, filename)
                    image.save(save_path)
                    
                    ocr_start = time.perf_counter()
                    # Run OCR in a worker thread so one slow API call does not block
                    # the event loop for other users/tasks.
                    table_data = await asyncio.to_thread(ocr_image_google_vision, save_path)
                    ocr_duration = time.perf_counter() - ocr_start
                    logger.info(f"⏱️ OCR duration for {filename}: {ocr_duration:.2f}s")
                    
                    # Send to the Khodalmaa API.
                    await post_data(table_data, save_path, user_info=user)
                    cycle_duration = time.perf_counter() - cycle_start
                    logger.info(
                        f"{user['name']}: end-to-end capture cycle for {filename}: "
                        f"{cycle_duration:.2f}s"
                    )
                    
                    capture_count += 1
                    logger.info(f"📊 {user['name']}: Capture #{capture_count}, OCR completed")
                    
                    # Clean up image if not saving
                    if not self.config['ocr']['save_images']:
                        os.remove(save_path)
                        
                except Exception as e:
                    logger.error(f"❌ Capture error for {user['name']}: {e}")
                    await asyncio.sleep(5)  # Short delay on error before retrying
                
                # Wait before next capture
                await asyncio.sleep(interval)
                
        except Exception as e:
            logger.error(f"❌ Fatal error in capture process for {user['name']}: {e}")
    
    async def capture_via_intercept(self, page, user):
        """Capture images by intercepting living-screenshot network responses instead of screenshotting."""
        try:
            logger.info(f"🔗 [INTERCEPT] Starting network intercept capture for {user['name']}")

            user_images_dir = os.path.join(self.config['ocr']['images_dir'], user['id'])
            if not os.path.exists(user_images_dir):
                os.makedirs(user_images_dir)

            capture_count = 0
            max_captures = user.get('max_captures', 2000)
            interval = user.get('capture_interval', 5)
            midplay_recovery_cooldown = int(
                self.config.get('dashboard', {}).get('midplay_recovery_cooldown_seconds', 45)
            )
            last_midplay_recovery_at = 0
            image_queue = asyncio.Queue()

            async def on_response(response):
                """Listener that catches living-screenshot responses and queues them."""
                try:
                    if "living-screenshot" in response.url and response.status == 200:
                        content_type = response.headers.get("content-type", "")
                        body = await response.body()
                        if not body:
                            return
                        if "image" in content_type:
                            await image_queue.put(body)
                        elif "json" in content_type:
                            data = json.loads(body)
                            img_b64 = data.get("data") or data.get("image") or data.get("screenshot")
                            if img_b64:
                                if "," in img_b64:
                                    img_b64 = img_b64.split(",", 1)[1]
                                await image_queue.put(base64.b64decode(img_b64))
                        else:
                            await image_queue.put(body)
                except Exception as e:
                    logger.debug(f"[INTERCEPT] Skipped response {response.url}: {e}")

            page.on("response", on_response)

            logger.info(f"🌐 [INTERCEPT] Navigating to live view page...")
            await page.goto(self.config['dashboard']['live_view_url'], wait_until='domcontentloaded', timeout=0)
            await asyncio.sleep(5)

            # Hide dialogs if present (same as original)
            dialog_selectors = ['.dialog-content', '.mask.global-guide-dialog', '.dialog.guide-first']
            for dialog_selector in dialog_selectors:
                try:
                    dialog = page.locator(dialog_selector)
                    if await dialog.count() > 0 and await dialog.first.is_visible():
                        await page.evaluate(f"""() => {{
                            const d = document.querySelector('{dialog_selector}');
                            if (d) d.style.display = 'none';
                        }}""")
                except Exception:
                    pass

            # Click play button if present
            play_button_selector = self.config['dashboard']['selectors'].get('play_button', '.play-btn')
            for attempt in range(12):
                try:
                    play_button = page.locator(play_button_selector)
                    if await play_button.count() > 0 and await play_button.first.is_visible():
                        logger.info(f"🔘 [INTERCEPT] Clicking play button...")
                        await play_button.first.click()
                        await asyncio.sleep(2)
                        break
                except Exception:
                    pass
                await asyncio.sleep(5)

            logger.info(f"🔄 [INTERCEPT] Listening for living-screenshot responses for {user['name']} "
                         f"(max: {max_captures}, interval: {interval}s)")

            while capture_count < max_captures:
                try:
                    image_bytes = await asyncio.wait_for(image_queue.get(), timeout=interval + 30)
                except asyncio.TimeoutError:
                    logger.warning(f"⚠️ [INTERCEPT] No living-screenshot received in {interval + 30}s, "
                                    f"still waiting...")
                    now = time.monotonic()
                    if (
                        capture_count > 0
                        and now - last_midplay_recovery_at >= midplay_recovery_cooldown
                    ):
                        await self.recover_midplay_stream(
                            page,
                            user,
                            f"no live screenshot for {interval + 30}s"
                        )
                        last_midplay_recovery_at = time.monotonic()
                    continue

                try:
                    image = Image.open(BytesIO(image_bytes))
                    raw_width, raw_height = image.size
                    if is_too_small_for_ocr(image):
                        logger.warning(
                            f"[INTERCEPT] Skipping tiny capture for {user['name']}: "
                            f"{raw_width}x{raw_height}. Waiting for a full-resolution frame."
                        )
                        await asyncio.sleep(interval)
                        continue

                    image = prepare_image_for_ocr(image)
                    if image.size != (raw_width, raw_height):
                        logger.info(
                            f"[INTERCEPT] Enhanced capture for OCR: {raw_width}x{raw_height} -> "
                            f"{image.width}x{image.height}"
                        )

                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    filename = f"intercept_capture_{user['id']}_{timestamp}.png"
                    save_path = os.path.join(user_images_dir, filename)
                    image.save(save_path)

                    ocr_start = time.perf_counter()
                    table_data = await asyncio.to_thread(ocr_image_google_vision, save_path)
                    ocr_duration = time.perf_counter() - ocr_start
                    logger.info(f"⏱️ [INTERCEPT] OCR duration for {filename}: {ocr_duration:.2f}s")

                    await post_data(table_data, save_path, user_info=user)

                    capture_count += 1
                    logger.info(f"📊 [INTERCEPT] {user['name']}: Capture #{capture_count}, OCR completed")

                    if not self.config['ocr']['save_images']:
                        os.remove(save_path)

                except Exception as e:
                    logger.error(f"❌ [INTERCEPT] Processing error for {user['name']}: {e}")

                await asyncio.sleep(interval)

        except Exception as e:
            logger.error(f"❌ [INTERCEPT] Fatal error for {user['name']}: {e}")

    async def run_user(self, user, user_index):
        """Run a complete session for one user with persistent browser context"""
        user_data_dir = self.get_user_data_dir(user_index)
        logger.info(f"🚀 Starting session for {user['name']} (User {user_index + 1}) with profile: {user_data_dir}")
        
        try:
            async with async_playwright() as p:
                # Launch persistent context for this user
                context = await p.chromium.launch_persistent_context(
                    user_data_dir=user_data_dir,
                    headless=False,
                    viewport=BROWSER_CONFIG['viewport'],
                    device_scale_factor=BROWSER_CONFIG['device_scale_factor'],
                    user_agent=BROWSER_CONFIG['user_agent'],
                    args=[
                        "--hide-crash-restore-bubble",
                        "--disable-session-crashed-bubble",
                    ],
                )
                
                # Persistent contexts often reopen a blank/restored tab. Reuse the
                # first page and close extra blank tabs so the live screen stays front.
                page = context.pages[0] if context.pages else await context.new_page()
                page = await self.focus_working_page(context, page)
                await page.set_viewport_size(BROWSER_CONFIG['viewport'])
                await page.bring_to_front()
                
                try:
                    # Login
                    login_success = await self.login_user(page, user)
                    await asyncio.sleep(3)  # Wait after login
                    page = await self.focus_working_page(context, page)
                    await page.set_viewport_size(BROWSER_CONFIG['viewport'])
                    if not login_success:
                        logger.error(f"Failed to login {user['name']}, skipping session")
                        return
                    
                    # Start capture process (choose method from config)
                    capture_method = self.config.get('dashboard', {}).get('capture_method', 'screenshot')
                    if capture_method == 'intercept':
                        logger.info(f"📡 Using network intercept capture for {user['name']}")
                        await self.capture_via_intercept(page, user)
                    else:
                        logger.info(f"📸 Using screenshot capture for {user['name']}")
                        await self.capture_and_process(page, user)
                    
                finally:
                    # Ensure we always close the context properly
                    await context.close()
                    logger.info(f"🏁 Session completed for {user['name']}")
                    
        except Exception as e:
            logger.error(f"❌ Session error for {user['name']}: {e}")
    
    async def run_all_users(self):
        """Run sessions for all enabled users concurrently"""
        enabled_users = [user for user in self.config['users'] if user.get('enabled', True)]
        
        if not enabled_users:
            logger.warning("⚠️ No enabled users found in configuration")
            return
        
        await self.ensure_playwright_browsers()
        logger.info(f"🎯 Starting sessions for {len(enabled_users)} enabled users")
        
        # Create tasks for all enabled users
        tasks = []
        for index, user in enumerate(enabled_users):
            task = asyncio.create_task(self.run_user(user, index))
            tasks.append(task)
            self.active_tasks.append(task)
        
        # Wait for all tasks to complete
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        except KeyboardInterrupt:
            logger.info("🛑 Received interrupt signal, stopping all sessions...")
            for task in self.active_tasks:
                task.cancel()
            await asyncio.gather(*self.active_tasks, return_exceptions=True)
        finally:
            logger.info("🏁 All user sessions completed")

async def main():
    """Main entry point"""
    try:
        watcher = MultiUserWatcher()
        await watcher.run_all_users()
    except KeyboardInterrupt:
        logger.info("🛑 Multi-user watcher stopped by user")
    except Exception as e:
        logger.error(f"❌ Multi-user watcher error: {e}")

if __name__ == "__main__":
    asyncio.run(main()) 
