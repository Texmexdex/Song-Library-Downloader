"""
Tex's Auto Tune Downloader - Music Library Downloader
A GUI application to download your entire Suno AI music library.
Uses direct API calls instead of the buggy SunoAI library.
By TexTypeTools
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading
import os
import re
import sys
import time
import shutil
import sqlite3
import json
import base64
import struct
import tempfile
import subprocess
import traceback
from datetime import datetime
from typing import Optional, List, Dict, Any, Tuple
from pathlib import Path
import requests


class BrowserCookieExtractor:
    """Extract Suno cookies from installed browsers automatically."""
    
    SUNO_DOMAINS = ['.suno.com', 'suno.com', '.clerk.suno.com', 'clerk.suno.com',
                    '.auth.suno.com', 'auth.suno.com']
    
    def __init__(self, log_callback=None):
        self.log = log_callback or print
    
    def find_cookies(self) -> List[Dict[str, Any]]:
        """Try all available browsers and return results.
        Returns list of dicts: {'browser': str, 'cookie_string': str, 'method': str}
        """
        results = []
        
        # Try Firefox first (most reliable - no encryption)
        try:
            firefox_cookie = self._try_firefox()
            if firefox_cookie:
                results.append({
                    'browser': 'Firefox',
                    'cookie_string': firefox_cookie,
                    'method': 'direct'
                })
        except Exception as e:
            self.log(f"Firefox: {e}")
        
        # Try Chrome/Edge via browser_cookie3 if available
        try:
            import browser_cookie3
            for browser_name, browser_fn in [
                ('Chrome', browser_cookie3.chrome),
                ('Edge', browser_cookie3.edge),
            ]:
                try:
                    cookie_str = self._try_browser_cookie3(browser_fn, browser_name)
                    if cookie_str:
                        results.append({
                            'browser': browser_name,
                            'cookie_string': cookie_str,
                            'method': 'browser_cookie3'
                        })
                except Exception as e:
                    err_msg = str(e).lower()
                    if 'admin' in err_msg:
                        self.log(f"{browser_name}: Needs admin rights (Chrome 127+ encryption)")
                    else:
                        self.log(f"{browser_name} (browser_cookie3): {e}")
                    
                    # Fall back to direct DPAPI for this browser
                    self.log(f"{browser_name}: browser_cookie3 failed; using fallback: direct DPAPI cookie read")
                    for name, path in self._get_chromium_paths():
                        if name == browser_name:
                            try:
                                cookie_str = self._try_chromium_direct(name, path)
                                if cookie_str:
                                    results.append({
                                        'browser': name,
                                        'cookie_string': cookie_str,
                                        'method': 'direct_dpapi'
                                    })
                            except Exception as e2:
                                self.log(f"{name} (direct fallback): {e2}")
                            break
        except ImportError:
            self.log("browser_cookie3 not installed (install with: pip install browser_cookie3); using fallback: direct cookie reading...")
            
            # Try direct DPAPI decryption for Chrome/Edge
            for browser_name, user_data_path in self._get_chromium_paths():
                try:
                    cookie_str = self._try_chromium_direct(browser_name, user_data_path)
                    if cookie_str:
                        results.append({
                            'browser': browser_name,
                            'cookie_string': cookie_str,
                            'method': 'direct_dpapi'
                        })
                except Exception as e:
                    self.log(f"{browser_name} (direct): {e}")
        
        return results
    
    def _get_chromium_paths(self) -> List[Tuple[str, str]]:
        """Get paths to Chromium-based browser user data directories."""
        local_app_data = os.environ.get('LOCALAPPDATA', '')
        app_data = os.environ.get('APPDATA', '')
        
        paths = []
        
        chrome_path = os.path.join(local_app_data, 'Google', 'Chrome', 'User Data')
        if os.path.exists(chrome_path):
            paths.append(('Chrome', chrome_path))
        
        edge_path = os.path.join(local_app_data, 'Microsoft', 'Edge', 'User Data')
        if os.path.exists(edge_path):
            paths.append(('Edge', edge_path))
        
        brave_path = os.path.join(local_app_data, 'BraveSoftware', 'Brave-Browser', 'User Data')
        if os.path.exists(brave_path):
            paths.append(('Brave', brave_path))
        
        return paths
    
    def _try_firefox(self) -> Optional[str]:
        """Extract Suno cookies from Firefox's cookies.sqlite (unencrypted)."""
        profiles_dir = os.path.join(os.environ.get('APPDATA', ''), 'Mozilla', 'Firefox', 'Profiles')
        
        if not os.path.exists(profiles_dir):
            return None
        
        # Find all Firefox profiles
        cookies_found = []
        
        for profile_name in os.listdir(profiles_dir):
            profile_path = os.path.join(profiles_dir, profile_name)
            cookies_db = os.path.join(profile_path, 'cookies.sqlite')
            
            if not os.path.isfile(cookies_db):
                continue
            
            self.log(f"Firefox: Checking profile '{profile_name}'...")
            
            # Copy the database to avoid lock issues
            temp_db = os.path.join(tempfile.gettempdir(), f'suno_ff_cookies_{profile_name}.sqlite')
            try:
                shutil.copy2(cookies_db, temp_db)
            except (PermissionError, OSError) as e:
                self.log(f"Firefox: Can't copy cookie DB (browser might be locked): {e}")
                continue
            
            try:
                conn = sqlite3.connect(temp_db)
                cursor = conn.cursor()
                
                # Query for Suno-related cookies
                placeholders = ','.join(['?' for _ in self.SUNO_DOMAINS])
                # Use LIKE for subdomain matching
                query = "SELECT name, value, host FROM moz_cookies WHERE " + \
                        " OR ".join(["host LIKE ?" for _ in self.SUNO_DOMAINS])
                like_patterns = [f'%{d.lstrip(".")}%' for d in self.SUNO_DOMAINS]
                
                cursor.execute(query, like_patterns)
                rows = cursor.fetchall()
                conn.close()
                
                if rows:
                    # Build cookie string
                    cookie_parts = []
                    for name, value, host in rows:
                        if value:  # Skip empty values
                            cookie_parts.append(f"{name}={value}")
                    
                    if cookie_parts:
                        cookie_str = '; '.join(cookie_parts)
                        self.log(f"Firefox: Found {len(cookie_parts)} Suno cookies in profile '{profile_name}'")
                        cookies_found.append(cookie_str)
                
            except sqlite3.Error as e:
                self.log(f"Firefox: SQLite error in profile '{profile_name}': {e}")
            finally:
                try:
                    os.remove(temp_db)
                except OSError:
                    pass
        
        # Return the longest cookie string (most complete session)
        if cookies_found:
            return max(cookies_found, key=len)
        return None
    
    def _try_browser_cookie3(self, browser_fn, browser_name: str) -> Optional[str]:
        """Extract cookies using browser_cookie3 library."""
        import browser_cookie3
        
        self.log(f"{browser_name}: Attempting extraction via browser_cookie3...")
        
        try:
            cj = browser_fn(domain_name=".suno.com")
        except Exception as e:
            # Try without domain filter
            self.log(f"{browser_name}: Domain filter failed, trying broad extraction...")
            cj = browser_fn()
        
        # Filter for Suno cookies
        cookie_parts = []
        for cookie in cj:
            if any(domain in cookie.domain for domain in ['suno.com', 'clerk.suno.com', 'auth.suno.com']):
                cookie_parts.append(f"{cookie.name}={cookie.value}")
        
        if cookie_parts:
            cookie_str = '; '.join(cookie_parts)
            self.log(f"{browser_name}: Found {len(cookie_parts)} Suno cookies")
            return cookie_str
        
        return None
    
    def _try_chromium_direct(self, browser_name: str, user_data_path: str) -> Optional[str]:
        """Try to directly decrypt Chromium cookies using DPAPI (Windows).
        
        Note: This works for Chrome < 127 or when app-bound encryption is not active.
        For newer Chrome versions, this may fail and the user will need to use
        the manual method or install browser_cookie3.
        """
        try:
            import win32crypt
        except ImportError:
            self.log(f"{browser_name}: pywin32 not installed, skipping direct decryption")
            return None
        
        try:
            from Cryptodome.Cipher import AES
        except ImportError:
            try:
                from Crypto.Cipher import AES
            except ImportError:
                self.log(f"{browser_name}: pycryptodome not installed, skipping direct decryption")
                return None
        
        # Get the encryption key from Local State
        local_state_path = os.path.join(user_data_path, 'Local State')
        if not os.path.exists(local_state_path):
            return None
        
        try:
            with open(local_state_path, 'r', encoding='utf-8') as f:
                local_state = json.load(f)
            
            encrypted_key = base64.b64decode(local_state['os_crypt']['encrypted_key'])
            # Remove 'DPAPI' prefix
            encrypted_key = encrypted_key[5:]
            # Decrypt with DPAPI
            decrypted_key = win32crypt.CryptUnprotectData(encrypted_key, None, None, None, 0)[1]
        except Exception as e:
            self.log(f"{browser_name}: Failed to get encryption key: {e}")
            return None
        
        # Find the Cookies database
        cookies_db = None
        for profile in ['Default', 'Profile 1', 'Profile 2', 'Profile 3']:
            candidate = os.path.join(user_data_path, profile, 'Network', 'Cookies')
            if os.path.exists(candidate):
                cookies_db = candidate
                break
            # Older Chrome versions
            candidate = os.path.join(user_data_path, profile, 'Cookies')
            if os.path.exists(candidate):
                cookies_db = candidate
                break
        
        if not cookies_db:
            self.log(f"{browser_name}: Cookies database not found")
            return None
        
        # Copy to avoid lock
        temp_db = os.path.join(tempfile.gettempdir(), f'suno_{browser_name.lower()}_cookies.sqlite')
        try:
            shutil.copy2(cookies_db, temp_db)
        except (PermissionError, OSError) as e:
            self.log(f"{browser_name}: Can't copy cookie DB (close the browser first?): {e}")
            return None
        
        try:
            conn = sqlite3.connect(temp_db)
            cursor = conn.cursor()
            
            # Query Suno cookies
            query = "SELECT name, encrypted_value, host_key FROM cookies WHERE " + \
                    " OR ".join(["host_key LIKE ?" for _ in self.SUNO_DOMAINS])
            like_patterns = [f'%{d.lstrip(".")}%' for d in self.SUNO_DOMAINS]
            
            cursor.execute(query, like_patterns)
            rows = cursor.fetchall()
            conn.close()
            
            cookie_parts = []
            failed = 0
            first_err = None
            for name, encrypted_value, host_key in rows:
                try:
                    decrypted = self._decrypt_chromium_value(encrypted_value, decrypted_key)
                    if decrypted:
                        cookie_parts.append(f"{name}={decrypted}")
                except Exception as e:
                    failed += 1
                    if first_err is None:
                        first_err = f"{name}: {e}"
            if failed:
                self.log(f"{browser_name}: {failed} of {len(rows)} Suno cookies could not be decrypted "
                         f"(first error - {first_err}). The session may be incomplete; "
                         f"if login fails, use Firefox or the manual cookie method.")
            
            if cookie_parts:
                cookie_str = '; '.join(cookie_parts)
                self.log(f"{browser_name}: Found {len(cookie_parts)} Suno cookies")
                return cookie_str
                
        except sqlite3.Error as e:
            self.log(f"{browser_name}: SQLite error: {e}")
        finally:
            try:
                os.remove(temp_db)
            except OSError:
                pass
        
        return None
    
    def _decrypt_chromium_value(self, encrypted_value: bytes, key: bytes) -> Optional[str]:
        """Decrypt a Chromium encrypted cookie value."""
        if not encrypted_value:
            return None
        
        try:
            # Check for v10/v11 prefix (AES-256-GCM)
            if encrypted_value[:3] in (b'v10', b'v11'):
                nonce = encrypted_value[3:15]
                ciphertext = encrypted_value[15:]
                
                try:
                    from Cryptodome.Cipher import AES
                except ImportError:
                    from Crypto.Cipher import AES
                
                cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
                decrypted = cipher.decrypt_and_verify(ciphertext[:-16], ciphertext[-16:])
                return decrypted.decode('utf-8')
            
            # v20 prefix means app-bound encryption (Chrome 127+)
            elif encrypted_value[:3] == b'v20':
                # Can't decrypt app-bound encryption without the browser process
                raise RuntimeError("v20 app-bound encryption (Chrome 127+) can't be decrypted "
                                   "outside the browser - use Firefox or the manual cookie method")
            
            else:
                # Old-style DPAPI encryption (no version prefix)
                try:
                    import win32crypt
                except ImportError as e:
                    raise RuntimeError(f"pywin32 not installed ({e}); install with: pip install pywin32")
                decrypted = win32crypt.CryptUnprotectData(encrypted_value, None, None, None, 0)[1]
                return decrypted.decode('utf-8')
                    
        except Exception as e:
            # Let the caller count and report it instead of quietly dropping the cookie
            raise RuntimeError(f"decrypt failed: {e}") from e


class SunoAPI:
    """Direct Suno API client - bypasses the buggy library."""
    
    BASE_URL = 'https://studio-api.prod.suno.com'
    CLERK_BASE_URL = 'https://auth.suno.com'
    
    def __init__(self, cookie: str):
        self.cookie = cookie.strip()
        
        # Validate cookie format
        if not self.cookie:
            raise Exception("Cookie is empty!")
        
        if len(self.cookie) < 100:
            raise Exception(
                f"Cookie is too short ({len(self.cookie)} chars). "
                "A valid Suno cookie should be 1000+ characters. "
                "Make sure you copied the ENTIRE cookie value."
            )
        
        # Check if it looks like a valid cookie
        if '=' not in self.cookie:
            raise Exception(
                "Cookie doesn't look valid (no '=' found). "
                "Make sure you copied the cookie value, not the header name."
            )
        
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'Origin': 'https://suno.com',
            'Referer': 'https://suno.com/',
            'Sec-Fetch-Dest': 'empty',
            'Sec-Fetch-Mode': 'cors',
            'Sec-Fetch-Site': 'same-site',
            'Cookie': self.cookie
        })
        self.current_token = None
        self.session_id = None
        
        # Try to extract session token directly from cookie
        self._extract_session_token_from_cookie()
    
    def _extract_session_token_from_cookie(self):
        """Try to extract JWT token from __session cookie."""
        import re
        match = re.search(r'__session=([^;]+)', self.cookie)
        if match:
            token = match.group(1)
            print(f"DEBUG - Found __session token in cookie (length: {len(token)})")
            # This is already a JWT token, we can use it directly
            self.current_token = token
            self.session.headers['Authorization'] = f"Bearer {token}"
            return True
        return False
    
    def get_session_id(self) -> str:
        """Get session ID from Clerk. Tries multiple URL variants."""
        # Try multiple Clerk URL and version combinations
        clerk_urls = [
            f"{self.CLERK_BASE_URL}/v1/client?__clerk_api_version=2025-11-10&_clerk_js_version=5.117.0",
            f"{self.CLERK_BASE_URL}/v1/client?_clerk_js_version=5.117.0",
            f"{self.CLERK_BASE_URL}/v1/client?_clerk_js_version=4.73.2",
            "https://clerk.suno.com/v1/client?_clerk_js_version=5.117.0",
            "https://clerk.suno.com/v1/client?_clerk_js_version=4.73.2",
            "https://clerk.suno.com/v1/client?__clerk_api_version=2025-11-10&_clerk_js_version=5.117.0",
        ]
        
        last_error = None
        
        for url in clerk_urls:
            try:
                print(f"DEBUG - Trying Clerk URL: {url}")
                response = self.session.get(url, timeout=10)
                print(f"DEBUG - Clerk response: status={response.status_code}, len={len(response.content)}")
                
                if response.status_code != 200:
                    print(f"DEBUG - Non-200 from Clerk: {response.text[:200]}")
                    continue
                
                if not response.content or not response.text.strip():
                    print("DEBUG - Empty response from Clerk, trying next URL...")
                    continue
                
                data = response.json()
                
                if not data.get('response'):
                    print(f"DEBUG - No 'response' key. Keys: {list(data.keys())}")
                    # Some versions wrap differently
                    if 'client' in data:
                        data = {'response': data['client']}
                    elif 'sessions' in data:
                        data = {'response': data}
                    else:
                        print(f"DEBUG - Unexpected structure: {str(data)[:300]}")
                        continue
                
                resp = data['response']
                
                print(f"DEBUG - Response keys: {list(resp.keys())}")
                print(f"DEBUG - Sessions count: {len(resp.get('sessions', []))}")
                print(f"DEBUG - Last active: {resp.get('last_active_session_id')}")
                
                # Get the session ID
                self.session_id = resp.get('last_active_session_id')
                
                if not self.session_id:
                    sessions = resp.get('sessions', [])
                    if sessions and len(sessions) > 0:
                        self.session_id = sessions[0].get('id')
                        print(f"DEBUG - Using first session ID: {self.session_id}")
                
                if self.session_id:
                    print(f"DEBUG - Got session ID: {self.session_id}")
                    return self.session_id
                else:
                    print("DEBUG - No session ID found in this response")
                    continue
                    
            except requests.exceptions.JSONDecodeError as e:
                print(f"DEBUG - JSON decode error for {url}: {e}")
                print(f"DEBUG - Raw response: {response.text[:200]}")
                last_error = e
                continue
            except requests.exceptions.RequestException as e:
                print(f"DEBUG - Request error for {url}: {e}")
                last_error = e
                continue
        
        raise Exception(
            f"Failed to get session ID from Clerk (last error: {last_error})\n\n"
            "TROUBLESHOOTING:\n"
            "1. Go to https://suno.com in your browser\n"
            "2. Make sure you're logged in\n"
            "3. Press F12 → Network tab\n"
            "4. Refresh the page (F5)\n"
            "5. Type 'client' in the filter box\n"
            "6. Click on a request to clerk/auth URL\n"
            "7. Copy the full 'cookie:' value from Request Headers\n"
            "8. Paste here and try again"
        )
        
        return self.session_id
    
    def renew_token(self) -> str:
        """Renew the JWT token."""
        if not self.session_id:
            self.get_session_id()
        
        # Try multiple URL patterns for token renewal
        token_urls = [
            f"{self.CLERK_BASE_URL}/v1/client/sessions/{self.session_id}/tokens?__clerk_api_version=2025-11-10&_clerk_js_version=5.117.0",
            f"{self.CLERK_BASE_URL}/v1/client/sessions/{self.session_id}/tokens?_clerk_js_version=5.117.0",
            f"https://clerk.suno.com/v1/client/sessions/{self.session_id}/tokens?_clerk_js_version=5.117.0",
            f"https://clerk.suno.com/v1/client/sessions/{self.session_id}/tokens?_clerk_js_version=4.73.2",
        ]
        
        for url in token_urls:
            try:
                print(f"DEBUG - Trying token URL: {url}")
                response = self.session.post(url, timeout=10)
                print(f"DEBUG - Token response: status={response.status_code}, len={len(response.content)}")
                
                if response.status_code != 200:
                    continue
                
                if not response.content or not response.text.strip():
                    continue
                
                data = response.json()
                token = data.get('jwt') or data.get('token')
                
                if token:
                    self.current_token = token
                    self.session.headers['Authorization'] = f"Bearer {token}"
                    print(f"DEBUG - Got fresh token (length: {len(token)})")
                    return self.current_token
                else:
                    print(f"DEBUG - No jwt in response. Keys: {list(data.keys())}")
                    
            except Exception as e:
                print(f"DEBUG - Token renewal error for {url}: {e}")
                continue
        
        # If all renewal attempts failed but we have an existing token, use it
        if self.current_token:
            print("DEBUG - Token renewal failed, using existing token from cookie")
            return self.current_token
        
        raise Exception("Failed to renew token from any Clerk endpoint")
    
    def get_user_id(self) -> str:
        """Get the user ID from the session token."""
        import json
        import base64
        
        if not self.current_token:
            raise Exception("No token available")
        
        # Decode JWT to get user ID
        try:
            # JWT format: header.payload.signature
            parts = self.current_token.split('.')
            if len(parts) != 3:
                raise Exception("Invalid JWT format")
            
            # Decode payload (add padding if needed)
            payload = parts[1]
            padding = 4 - len(payload) % 4
            if padding != 4:
                payload += '=' * padding
            
            decoded = base64.urlsafe_b64decode(payload)
            data = json.loads(decoded)
            
            # Check if token is expired
            exp = data.get('exp', 0)
            import time
            current_time = time.time()
            
            if exp < current_time:
                print(f"DEBUG - Token expired! exp={exp}, now={current_time}")
                raise Exception(
                    "Your session token has expired!\n\n"
                    "Please get a fresh cookie:\n"
                    "1. Go to https://suno.com\n"
                    "2. Press F12 → Network tab\n"
                    "3. Refresh the page (F5)\n"
                    "4. Click any request to suno.com\n"
                    "5. Copy the entire 'cookie:' value from Request Headers\n"
                    "6. Paste it into the app and try again"
                )
            
            # Extract user ID from claims
            user_id = (data.get('suno.com/claims/user_id') or 
                      data.get('https://suno.ai/claims/user_id') or
                      data.get('sub'))
            
            if not user_id:
                raise Exception(f"No user_id in token. Claims: {list(data.keys())}")
            
            print(f"DEBUG - Extracted user_id: {user_id}")
            return user_id
            
        except Exception as e:
            if "expired" in str(e).lower():
                raise e
            raise Exception(f"Failed to decode token: {e}")
    
    def get_all_songs(self, page_size: int = 100) -> List[Dict[str, Any]]:
        """Fetch all songs from the library using multiple endpoint strategies."""
        # Try to renew token, but don't fail if we already have one
        if not self.current_token:
            try:
                self.renew_token()
            except Exception as e:
                print(f"DEBUG - No token available and renewal failed: {e}")
                return []
        else:
            try:
                self.renew_token()
                print("DEBUG - Token renewed successfully")
            except Exception as e:
                print(f"DEBUG - Token renewal failed, using existing token: {e}")
        
        # Try multiple strategies to fetch songs
        songs = self._try_feed_v2_get(page_size)
        if songs:
            return songs
        
        songs = self._try_feed_simple_get(page_size)
        if songs:
            return songs
        
        songs = self._try_feed_v3_post(page_size)
        if songs:
            return songs
        
        print("DEBUG - All feed strategies failed")
        return []
    
    def _try_feed_simple_get(self, page_size: int) -> List[Dict[str, Any]]:
        """Try the simplest GET /api/feed/ endpoint."""
        all_songs = []
        page = 0
        
        print("DEBUG - Trying simple GET /api/feed/ endpoint...")
        
        while True:
            url = f"{self.BASE_URL}/api/feed/"
            params = {"page": page}
            
            try:
                response = self.session.get(url, params=params, timeout=30)
                print(f"DEBUG - [simple GET] page={page}, status={response.status_code}, len={len(response.content)}")
                
                if response.status_code == 401:
                    print("DEBUG - [simple GET] Got 401, renewing token...")
                    self.renew_token()
                    response = self.session.get(url, params=params, timeout=30)
                    print(f"DEBUG - [simple GET] After renewal: status={response.status_code}")
                
                if response.status_code == 404:
                    print("DEBUG - [simple GET] 404 - endpoint doesn't exist")
                    return []
                
                if response.status_code == 429:
                    retry_after = int(response.headers.get('Retry-After', 10))
                    wait_time = max(retry_after, 10)
                    print(f"DEBUG - [simple GET] Rate limited! Waiting {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                
                if response.status_code != 200:
                    print(f"DEBUG - [simple GET] Non-200: {response.text[:300]}")
                    if all_songs:
                        break
                    return []
                
                if not response.content or not response.text.strip():
                    print("DEBUG - [simple GET] Empty response")
                    if all_songs:
                        break
                    return []
                
                data = response.json()
                
                if isinstance(data, list):
                    if not data:
                        break
                    all_songs.extend(data)
                    print(f"DEBUG - [simple GET] Got {len(data)} songs, total: {len(all_songs)}")
                    if len(data) < page_size:
                        break
                    page += 1
                elif isinstance(data, dict):
                    songs = data.get('clips', []) or data.get('songs', []) or data.get('data', [])
                    has_more = data.get('has_more', False)
                    if not songs:
                        break
                    all_songs.extend(songs)
                    print(f"DEBUG - [simple GET] Got {len(songs)} songs, total: {len(all_songs)}")
                    if not has_more:
                        break
                    page += 1
                else:
                    break
                
                time.sleep(0.3)
                
            except requests.exceptions.JSONDecodeError as e:
                print(f"DEBUG - [simple GET] JSON decode error: {e}")
                print(f"DEBUG - [simple GET] Raw: {response.text[:200]}")
                if all_songs:
                    break
                return []
            except Exception as e:
                print(f"DEBUG - [simple GET] Error: {e}")
                if all_songs:
                    break
                return []
        
        if all_songs:
            print(f"DEBUG - [simple GET] Success! Total: {len(all_songs)} songs")
        return all_songs
    
    def _try_feed_v2_get(self, page_size: int) -> List[Dict[str, Any]]:
        """Try GET /api/feed/v2 endpoint with pagination."""
        all_songs = []
        page = 0
        
        print("DEBUG - Trying GET /api/feed/v2 endpoint...")
        
        while True:
            url = f"{self.BASE_URL}/api/feed/v2"
            params = {"page": page, "page_size": page_size}
            
            try:
                response = self.session.get(url, params=params, timeout=30)
                print(f"DEBUG - [v2 GET] page={page}, status={response.status_code}, len={len(response.content)}")
                
                if response.status_code == 401:
                    print("DEBUG - [v2 GET] Got 401, renewing token...")
                    self.renew_token()
                    response = self.session.get(url, params=params, timeout=30)
                    print(f"DEBUG - [v2 GET] After renewal: status={response.status_code}")
                
                if response.status_code == 404:
                    print("DEBUG - [v2 GET] 404 - endpoint doesn't exist")
                    return []
                
                if response.status_code == 429:
                    # Rate limited - wait and retry
                    retry_after = int(response.headers.get('Retry-After', 10))
                    wait_time = max(retry_after, 10)
                    print(f"DEBUG - [v2 GET] Rate limited! Waiting {wait_time}s before retry...")
                    time.sleep(wait_time)
                    continue
                
                if response.status_code != 200:
                    print(f"DEBUG - [v2 GET] Non-200: {response.text[:300]}")
                    if all_songs:
                        break
                    return []
                
                if not response.content or not response.text.strip():
                    print("DEBUG - [v2 GET] Empty response")
                    if all_songs:
                        break
                    return []
                
                data = response.json()
                
                if isinstance(data, list):
                    if not data:
                        break
                    all_songs.extend(data)
                    print(f"DEBUG - [v2 GET] Got {len(data)} songs, total: {len(all_songs)}")
                    if len(data) < page_size:
                        break
                    page += 1
                elif isinstance(data, dict):
                    print(f"DEBUG - [v2 GET] Response keys: {list(data.keys())}")
                    songs = data.get('clips', []) or data.get('songs', []) or data.get('data', [])
                    has_more = data.get('has_more', False)
                    if not songs:
                        break
                    all_songs.extend(songs)
                    print(f"DEBUG - [v2 GET] Got {len(songs)} songs, total: {len(all_songs)}")
                    if not has_more:
                        break
                    page += 1
                else:
                    break
                
                time.sleep(0.3)
                
            except requests.exceptions.JSONDecodeError as e:
                print(f"DEBUG - [v2 GET] JSON decode error: {e}")
                print(f"DEBUG - [v2 GET] Raw: {response.text[:200]}")
                if all_songs:
                    break
                return []
            except Exception as e:
                print(f"DEBUG - [v2 GET] Error: {e}")
                if all_songs:
                    break
                return []
        
        if all_songs:
            print(f"DEBUG - [v2 GET] Success! Total: {len(all_songs)} songs")
        return all_songs
    
    def _try_feed_v3_post(self, page_size: int) -> List[Dict[str, Any]]:
        """Try POST /api/feed/v3 endpoint with cursor-based pagination."""
        try:
            user_id = self.get_user_id()
        except Exception as e:
            print(f"DEBUG - [v3 POST] Failed to get user_id: {e}")
            return []
        
        all_songs = []
        cursor = None
        
        url = f"{self.BASE_URL}/api/feed/v3"
        print("DEBUG - Trying POST /api/feed/v3 endpoint...")
        
        while True:
            payload = {
                "limit": page_size,
                "filters": {
                    "disliked": "False",
                    "trashed": "False",
                    "fromStudioProject": {"presence": "False"},
                    "stem": {"presence": "False"},
                    "user": {
                        "presence": "True",
                        "userId": user_id
                    }
                }
            }
            
            if cursor:
                payload["cursor"] = cursor
            
            try:
                print(f"DEBUG - [v3 POST] cursor={cursor}")
                response = self.session.post(url, json=payload, timeout=30)
                print(f"DEBUG - [v3 POST] status={response.status_code}, len={len(response.content)}")
                
                if response.status_code == 401:
                    print("DEBUG - [v3 POST] Got 401, renewing token...")
                    self.renew_token()
                    response = self.session.post(url, json=payload, timeout=30)
                    print(f"DEBUG - [v3 POST] After renewal: status={response.status_code}")
                
                if response.status_code == 404:
                    print("DEBUG - [v3 POST] 404 - endpoint doesn't exist")
                    return []
                
                if response.status_code == 429:
                    retry_after = int(response.headers.get('Retry-After', 10))
                    wait_time = max(retry_after, 10)
                    print(f"DEBUG - [v3 POST] Rate limited! Waiting {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                
                if response.status_code != 200:
                    print(f"DEBUG - [v3 POST] Non-200: {response.text[:300]}")
                    if all_songs:
                        break
                    return []
                
                if not response.content or not response.text.strip():
                    print(f"DEBUG - [v3 POST] Empty response body")
                    print(f"DEBUG - [v3 POST] Headers: {dict(response.headers)}")
                    if all_songs:
                        break
                    return []
                
                data = response.json()
                
                if isinstance(data, dict):
                    print(f"DEBUG - [v3 POST] Keys: {list(data.keys())}")
                    songs = data.get('clips', []) or data.get('songs', []) or data.get('playlist_clips', []) or []
                    cursor = data.get('cursor') or data.get('next_cursor') or data.get('next')
                    print(f"DEBUG - [v3 POST] Got {len(songs)} songs, next cursor: {cursor}")
                elif isinstance(data, list):
                    songs = data
                    cursor = None
                else:
                    songs = []
                    cursor = None
                
                if not songs:
                    break
                
                all_songs.extend(songs)
                print(f"DEBUG - [v3 POST] Total so far: {len(all_songs)}")
                
                if not cursor:
                    break
                
                time.sleep(0.5)
                
            except requests.exceptions.JSONDecodeError as e:
                print(f"DEBUG - [v3 POST] JSON decode error: {e}")
                print(f"DEBUG - [v3 POST] Raw: {response.text[:300]}")
                if all_songs:
                    break
                return []
            except Exception as e:
                print(f"DEBUG - [v3 POST] Error: {e}")
                traceback.print_exc()
                return []
        
        if all_songs:
            print(f"DEBUG - [v3 POST] Success! Total: {len(all_songs)} songs")
        return all_songs
    
    def get_credits(self) -> Dict[str, Any]:
        """Get credit information."""
        self.renew_token()
        
        url = f"{self.BASE_URL}/api/billing/info/"
        response = self.session.get(url, timeout=10)
        response.raise_for_status()
        
        return response.json()
    
    def get_user_info(self) -> Dict[str, Any]:
        """Get user profile information."""
        self.renew_token()
        
        url = f"{self.BASE_URL}/api/user/info/"
        response = self.session.get(url, timeout=10)
        response.raise_for_status()
        
        return response.json()


class SunoHelper:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Tex's Auto Tune Downloader")
        self.root.geometry("900x850")
        self.root.minsize(800, 750)
        
        # Set window icon
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'app_icon.ico')
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except tk.TclError:
                pass
        
        # State
        self.api: Optional[SunoAPI] = None
        self.songs: List[Dict] = []
        self.is_downloading = False
        self.stop_requested = False
        self.download_thread: Optional[threading.Thread] = None
        self.total_size_bytes = 0
        self.estimated_speed_mbps = 10
        
        # Configure style
        self.setup_styles()
        
        # Build UI
        self.build_ui()
        
        # Default download path is empty - user picks their own
        self.path_var.set("")
    
    def setup_styles(self):
        """Configure ttk styles for slate grey chalkboard look."""
        style = ttk.Style()
        style.theme_use('clam')
        
        # Chalkboard palette
        self.colors = {
            'bg': '#2d2d2d',           # Slate grey background
            'bg_light': '#3a3a3a',     # Slightly lighter panels
            'bg_dark': '#242424',      # Darker insets
            'fg': '#d4d4d4',           # Chalk white text
            'fg_dim': '#888888',       # Dimmed text
            'fg_bright': '#f0f0f0',    # Bright white
            'accent': '#a0a0a0',       # Muted accent
            'border': '#4a4a4a',       # Subtle borders
            'btn_primary': '#505050',  # Button background
            'btn_text': '#e0e0e0',     # Button text
            'btn_action': '#5a5a5a',   # Action button
            'success': '#8fbc8f',      # Muted green
            'warning': '#d4a574',      # Muted orange
            'error': '#bc8f8f',        # Muted red
        }
        
        c = self.colors
        
        style.configure('TFrame', background=c['bg'])
        style.configure('TLabel', background=c['bg'], foreground=c['fg'], font=('Consolas', 10))
        style.configure('Title.TLabel', font=('Consolas', 16, 'bold'), foreground=c['fg_bright'])
        style.configure('Header.TLabel', font=('Consolas', 11, 'bold'), foreground=c['fg'])
        style.configure('Stats.TLabel', font=('Consolas', 12), foreground=c['accent'])
        style.configure('TButton', font=('Consolas', 10, 'bold'), padding=10)
        style.configure('Accent.TButton', font=('Consolas', 11, 'bold'))
        style.configure('TEntry', font=('Consolas', 10), padding=5)
        style.configure('TProgressbar', thickness=20, troughcolor=c['bg_dark'],
                       background=c['accent'])
        style.configure('Treeview', background=c['bg_dark'], foreground=c['fg'],
                       fieldbackground=c['bg_dark'], font=('Consolas', 9))
        style.configure('Treeview.Heading', background=c['bg_light'], foreground=c['fg_bright'],
                       font=('Consolas', 9, 'bold'))
        style.map('Treeview', background=[('selected', c['btn_primary'])])
        
        self.root.configure(bg=c['bg'])
    
    def build_ui(self):
        """Build the main user interface."""
        main_frame = ttk.Frame(self.root, padding=20)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Title
        title_label = ttk.Label(main_frame, text="Suno Library Downloader", style='Title.TLabel')
        title_label.pack(pady=(0, 5))
        
        subtitle = ttk.Label(main_frame, text="Tex's Auto Tune Downloader", 
                            font=('Consolas', 9), foreground=self.colors['fg_dim'])
        subtitle.pack(pady=(0, 20))
        
        # Cookie Section
        self.build_cookie_section(main_frame)
        
        # Directory Section
        self.build_directory_section(main_frame)
        
        # Action Buttons
        self.build_action_buttons(main_frame)
        
        # Stats Panel
        self.build_stats_panel(main_frame)
        
        # Song List
        self.build_song_list(main_frame)
        
        # Progress Section
        self.build_progress_section(main_frame)
        
        # Status Log
        self.build_status_log(main_frame)
        
        # Footer
        footer_frame = ttk.Frame(main_frame)
        footer_frame.pack(fill=tk.X, pady=(10, 0))
        tk.Label(footer_frame, text="TexTypeTools", bg=self.colors['bg'], fg=self.colors['border'],
                font=('Consolas', 8), anchor='center').pack(fill=tk.X)
    
    def build_cookie_section(self, parent):
        """Build the cookie input section."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, pady=(0, 15))
        
        header_frame = ttk.Frame(frame)
        header_frame.pack(fill=tk.X)
        
        ttk.Label(header_frame, text="Cookie", style='Header.TLabel').pack(side=tk.LEFT)
        
        help_btn = tk.Button(header_frame, text="? help", 
                            command=self.show_cookie_help,
                            bg=self.colors['bg_light'], fg=self.colors['fg_dim'], relief=tk.FLAT,
                            font=('Consolas', 9), cursor='hand2')
        help_btn.pack(side=tk.RIGHT)
        
        self.cookie_var = tk.StringVar()
        
        cookie_input_frame = ttk.Frame(frame)
        cookie_input_frame.pack(fill=tk.X, pady=(5, 0))
        
        cookie_entry = ttk.Entry(cookie_input_frame, textvariable=self.cookie_var, show='•', width=70)
        cookie_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        self.auto_detect_btn = tk.Button(cookie_input_frame, text="Auto-detect", 
                                        command=self.auto_detect_cookie,
                                        bg=self.colors['btn_primary'], fg=self.colors['btn_text'],
                                        relief=tk.FLAT,
                                        font=('Consolas', 10, 'bold'), cursor='hand2', padx=15)
        self.auto_detect_btn.pack(side=tk.RIGHT, padx=(10, 0))
    
    def build_directory_section(self, parent):
        """Build the download directory selection."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, pady=(0, 15))
        
        ttk.Label(frame, text="Download Location", style='Header.TLabel').pack(anchor=tk.W)
        
        path_frame = ttk.Frame(frame)
        path_frame.pack(fill=tk.X, pady=(5, 0))
        
        self.path_var = tk.StringVar()
        path_entry = ttk.Entry(path_frame, textvariable=self.path_var, width=70)
        path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        browse_btn = tk.Button(path_frame, text="Browse", command=self.browse_directory,
                              bg=self.colors['bg_light'], fg=self.colors['btn_text'], relief=tk.FLAT,
                              font=('Consolas', 10), cursor='hand2', padx=15)
        browse_btn.pack(side=tk.RIGHT, padx=(10, 0))
        
        # "Only new songs" option
        options_frame = ttk.Frame(frame)
        options_frame.pack(fill=tk.X, pady=(8, 0))
        
        self.only_new_var = tk.BooleanVar(value=False)
        self.only_new_check = tk.Checkbutton(
            options_frame, text="Only download new songs (skip existing)",
            variable=self.only_new_var, command=self._on_only_new_changed,
            bg=self.colors['bg'], fg=self.colors['fg'], selectcolor=self.colors['bg_dark'],
            activebackground=self.colors['bg'], activeforeground=self.colors['fg_bright'],
            font=('Consolas', 9))
        self.only_new_check.pack(side=tk.LEFT)
        
        self.cutoff_label = tk.Label(options_frame, text="", bg=self.colors['bg'],
                                     fg=self.colors['fg_dim'],
                                     font=('Consolas', 9, 'italic'))
        self.cutoff_label.pack(side=tk.LEFT, padx=(10, 0))
    
    def build_action_buttons(self, parent):
        """Build the main action buttons."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, pady=(0, 20))
        
        self.fetch_btn = tk.Button(frame, text="Fetch Library", 
                                  command=self.fetch_library,
                                  bg=self.colors['btn_primary'], fg=self.colors['fg_bright'], 
                                  font=('Consolas', 11, 'bold'),
                                  relief=tk.FLAT, cursor='hand2', padx=30, pady=8)
        self.fetch_btn.pack(side=tk.LEFT, padx=(0, 10))
        
        self.download_btn = tk.Button(frame, text="Download", 
                                     command=self.start_download,
                                     bg=self.colors['btn_action'], fg=self.colors['fg_bright'],
                                     font=('Consolas', 11, 'bold'),
                                     relief=tk.FLAT, cursor='hand2', padx=30, pady=8,
                                     state=tk.DISABLED)
        self.download_btn.pack(side=tk.LEFT, padx=(0, 10))
        
        self.stop_btn = tk.Button(frame, text="Stop", 
                                 command=self.stop_download,
                                 bg=self.colors['bg_dark'], fg=self.colors['fg_dim'],
                                 font=('Consolas', 11, 'bold'),
                                 relief=tk.FLAT, cursor='hand2', padx=20, pady=8,
                                 state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT)
    
    def build_stats_panel(self, parent):
        """Build the statistics panel."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, pady=(0, 15))
        
        stats_frame = tk.Frame(frame, bg=self.colors['bg_dark'], padx=20, pady=12,
                              highlightbackground=self.colors['border'], highlightthickness=1)
        stats_frame.pack(fill=tk.X)
        
        self.songs_count_var = tk.StringVar(value="--")
        tk.Label(stats_frame, text="Songs", bg=self.colors['bg_dark'], fg=self.colors['fg_dim'], 
                font=('Consolas', 9)).grid(row=0, column=0, padx=20)
        tk.Label(stats_frame, textvariable=self.songs_count_var, bg=self.colors['bg_dark'],
                fg=self.colors['fg_bright'],
                font=('Consolas', 16, 'bold')).grid(row=1, column=0, padx=20)
        
        self.size_var = tk.StringVar(value="--")
        tk.Label(stats_frame, text="Size", bg=self.colors['bg_dark'], fg=self.colors['fg_dim'],
                font=('Consolas', 9)).grid(row=0, column=1, padx=20)
        tk.Label(stats_frame, textvariable=self.size_var, bg=self.colors['bg_dark'],
                fg=self.colors['fg_bright'],
                font=('Consolas', 16, 'bold')).grid(row=1, column=1, padx=20)
        
        self.time_var = tk.StringVar(value="--")
        tk.Label(stats_frame, text="ETA", bg=self.colors['bg_dark'], fg=self.colors['fg_dim'],
                font=('Consolas', 9)).grid(row=0, column=2, padx=20)
        tk.Label(stats_frame, textvariable=self.time_var, bg=self.colors['bg_dark'],
                fg=self.colors['fg_bright'],
                font=('Consolas', 16, 'bold')).grid(row=1, column=2, padx=20)
        
        stats_frame.grid_columnconfigure(0, weight=1)
        stats_frame.grid_columnconfigure(1, weight=1)
        stats_frame.grid_columnconfigure(2, weight=1)
    
    def build_song_list(self, parent):
        """Build the song list display."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True, pady=(0, 15))
        
        ttk.Label(frame, text="Library Contents", style='Header.TLabel').pack(anchor=tk.W)
        
        columns = ('title', 'created', 'status')
        self.song_tree = ttk.Treeview(frame, columns=columns, show='headings', height=8)
        
        self.song_tree.heading('title', text='Title')
        self.song_tree.heading('created', text='Created')
        self.song_tree.heading('status', text='Status')
        
        self.song_tree.column('title', width=400)
        self.song_tree.column('created', width=150)
        self.song_tree.column('status', width=100)
        
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.song_tree.yview)
        self.song_tree.configure(yscrollcommand=scrollbar.set)
        
        self.song_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=(5, 0))
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y, pady=(5, 0))
    
    def build_progress_section(self, parent):
        """Build the progress bar section."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, pady=(0, 15))
        
        info_frame = ttk.Frame(frame)
        info_frame.pack(fill=tk.X)
        
        self.progress_text_var = tk.StringVar(value="Ready")
        ttk.Label(info_frame, textvariable=self.progress_text_var).pack(side=tk.LEFT)
        
        self.eta_var = tk.StringVar(value="")
        ttk.Label(info_frame, textvariable=self.eta_var, foreground=self.colors['fg_dim']).pack(side=tk.RIGHT)
        
        self.progress_var = tk.DoubleVar(value=0)
        self.progress_bar = ttk.Progressbar(frame, variable=self.progress_var, 
                                           maximum=100, mode='determinate')
        self.progress_bar.pack(fill=tk.X, pady=(5, 0))
        
        self.percent_var = tk.StringVar(value="0%")
        ttk.Label(frame, textvariable=self.percent_var, font=('Consolas', 11, 'bold'),
                 foreground=self.colors['fg_bright']).pack(pady=(5, 0))
    
    def build_status_log(self, parent):
        """Build the status log area."""
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X)
        
        ttk.Label(frame, text="Log", style='Header.TLabel').pack(anchor=tk.W)
        
        self.log_text = scrolledtext.ScrolledText(frame, height=6, bg=self.colors['bg_dark'],
                                                  fg=self.colors['fg'],
                                                  font=('Consolas', 9), relief=tk.FLAT,
                                                  insertbackground=self.colors['fg'])
        self.log_text.pack(fill=tk.X, pady=(5, 0))
        self.log_text.configure(state='disabled')
    
    def log(self, message: str):
        """Add a message to the status log."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_line = f"[{timestamp}] {message}"
        print(log_line)
        self.log_text.configure(state='normal')
        self.log_text.insert(tk.END, log_line + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state='disabled')
    
    def show_cookie_help(self):
        """Show instructions for getting the Suno cookie."""
        help_text = """How to get your Suno Cookie:

1. Open Chrome/Edge and go to https://suno.com
2. Log in to your account
3. Press F12 to open Developer Tools
4. Click the "Network" tab
5. Refresh the page (F5)
6. In the filter box, type "client"
7. Click on a request that has "clerk" in the URL
8. Scroll down to "Request Headers"
9. Find "Cookie:" and copy the ENTIRE value

The cookie is VERY long (1000+ characters).
Make sure you get the whole thing!

TIP: Try the "🔑 Auto-detect" button first!
It can often find your cookie automatically from your browser."""

        messagebox.showinfo("How to Get Cookie", help_text)
    
    def auto_detect_cookie(self):
        """Auto-detect Suno cookie from installed browsers."""
        self.auto_detect_btn.configure(state=tk.DISABLED, text="Scanning...")
        self.log("Scanning browsers for Suno cookies...")
        
        threading.Thread(target=self._auto_detect_thread, daemon=True).start()
    
    def _auto_detect_thread(self):
        """Background thread for cookie auto-detection."""
        try:
            extractor = BrowserCookieExtractor(log_callback=lambda msg: self.root.after(0, lambda m=msg: self.log(m)))
            results = extractor.find_cookies()
            
            if not results:
                self.root.after(0, lambda: self._auto_detect_no_results())
            elif len(results) == 1:
                # Only one result, use it directly
                cookie_str = results[0]['cookie_string']
                browser = results[0]['browser']
                self.root.after(0, lambda: self._auto_detect_success(cookie_str, browser))
            else:
                # Multiple results, let user choose
                self.root.after(0, lambda: self._auto_detect_choose(results))
        
        except Exception as e:
            self.root.after(0, lambda: self.log(f"❌ Auto-detect error: {e}"))
            self.root.after(0, lambda: self._auto_detect_reset())
    
    def _auto_detect_no_results(self):
        """Handle no cookies found."""
        self._auto_detect_reset()
        self.log("❌ No Suno cookies found in any browser")
        
        msg = (
            "Could not find Suno cookies automatically.\n\n"
            "Possible reasons:\n"
            "• You're not logged into suno.com in any browser\n"
            "• Chrome/Edge 127+ uses app-bound encryption\n"
            "  (try running this app as Administrator)\n"
            "• Browser cookie database is locked (close browser first)\n\n"
            "Solutions (easiest first):\n"
            "1. Close your browser completely, then try again\n"
            "2. Right-click the app → 'Run as administrator'\n"
            "3. Log into suno.com in Firefox (easiest to extract)\n"
            "4. Use the manual method (click '❓ How to get cookie')"
        )
        messagebox.showwarning("No Cookies Found", msg)
    
    def _auto_detect_success(self, cookie_str: str, browser: str):
        """Handle successful cookie detection."""
        self._auto_detect_reset()
        self.cookie_var.set(cookie_str)
        self.log(f"✅ Cookie loaded from {browser} ({len(cookie_str)} chars)")
        
        # Check if it looks substantial enough
        if len(cookie_str) < 100:
            self.log("⚠️ Cookie seems short - it might be incomplete")
            messagebox.showwarning(
                "Cookie May Be Incomplete",
                f"Found a cookie from {browser} but it's only {len(cookie_str)} characters.\n"
                "A full Suno cookie is usually 1000+ characters.\n\n"
                "Try the manual method if this doesn't work."
            )
        else:
            messagebox.showinfo("Cookie Found!", 
                              f"Successfully loaded cookie from {browser}!\n"
                              f"({len(cookie_str)} characters)\n\n"
                              "Click 'Fetch Library' to continue.")
    
    def _auto_detect_choose(self, results: List[Dict]):
        """Show a dialog to choose between multiple browser results."""
        self._auto_detect_reset()
        
        # Create a selection dialog
        dialog = tk.Toplevel(self.root)
        dialog.title("Choose Browser")
        dialog.geometry("400x300")
        dialog.configure(bg=self.colors['bg'])
        dialog.transient(self.root)
        dialog.grab_set()
        
        # Center on parent
        dialog.geometry(f"+{self.root.winfo_x() + 250}+{self.root.winfo_y() + 200}")
        
        tk.Label(dialog, text="Multiple browsers found",
                bg=self.colors['bg'], fg=self.colors['fg_bright'],
                font=('Consolas', 11, 'bold')).pack(pady=(20, 10))
        
        tk.Label(dialog, text="Select which browser to use:",
                bg=self.colors['bg'], fg=self.colors['fg'],
                font=('Consolas', 10)).pack(pady=(0, 15))
        
        selected = tk.IntVar(value=0)
        
        for i, result in enumerate(results):
            browser = result['browser']
            cookie_len = len(result['cookie_string'])
            method = result['method']
            
            text = f"{browser} - {cookie_len} chars ({method})"
            rb = tk.Radiobutton(dialog, text=text, variable=selected, value=i,
                               bg=self.colors['bg'], fg=self.colors['fg'],
                               selectcolor=self.colors['bg_dark'],
                               activebackground=self.colors['bg'],
                               activeforeground=self.colors['fg_bright'],
                               font=('Consolas', 10))
            rb.pack(anchor=tk.W, padx=40, pady=5)
        
        def on_select():
            idx = selected.get()
            cookie_str = results[idx]['cookie_string']
            browser = results[idx]['browser']
            self.cookie_var.set(cookie_str)
            self.log(f"Cookie loaded from {browser} ({len(cookie_str)} chars)")
            dialog.destroy()
        
        tk.Button(dialog, text="Use Selected", command=on_select,
                 bg=self.colors['btn_primary'], fg=self.colors['fg_bright'],
                 font=('Consolas', 11, 'bold'),
                 relief=tk.FLAT, padx=30, pady=8, cursor='hand2').pack(pady=20)
    
    def _auto_detect_reset(self):
        """Reset the auto-detect button."""
        self.auto_detect_btn.configure(state=tk.NORMAL, text="Auto-detect")
    
    def browse_directory(self):
        """Open a directory picker dialog."""
        directory = filedialog.askdirectory(title="Select Download Location")
        if directory:
            self.path_var.set(directory)
            self._on_only_new_changed()
    
    def _on_only_new_changed(self):
        """Update the cutoff date label when the checkbox or path changes."""
        if self.only_new_var.get():
            download_path = self.path_var.get().strip()
            if download_path and os.path.isdir(download_path):
                cutoff = self._get_newest_file_date(download_path)
                existing_full, existing_prefix = self._get_existing_song_ids(download_path)
                
                # Count mp3 files
                mp3_count = sum(1 for f in os.listdir(download_path) if f.lower().endswith('.mp3'))
                
                if cutoff:
                    id_info = f"{len(existing_prefix)} matched" if existing_prefix else "no IDs found"
                    self.cutoff_label.configure(
                        text=f"({mp3_count} files, {id_info}, newest: {cutoff.strftime('%Y-%m-%d')})")
                    # Log sample filenames for debugging
                    self.log(f"📂 Found {mp3_count} .mp3 files in folder, {len(existing_prefix)} with recognizable IDs")
                    if existing_prefix:
                        sample = list(existing_prefix)[:3]
                        self.log(f"   Sample IDs: {sample}")
                else:
                    self.cutoff_label.configure(text="(folder empty — will download all)")
            else:
                self.cutoff_label.configure(text="(select a folder first)")
        else:
            self.cutoff_label.configure(text="")
    
    def _get_newest_file_date(self, directory: str) -> Optional[datetime]:
        """Find the modification date of the newest .mp3 file in a directory."""
        newest_time = None
        
        try:
            for filename in os.listdir(directory):
                if filename.lower().endswith('.mp3'):
                    filepath = os.path.join(directory, filename)
                    if os.path.isfile(filepath):
                        mtime = os.path.getmtime(filepath)
                        if newest_time is None or mtime > newest_time:
                            newest_time = mtime
        except OSError as e:
            self.log(f"⚠️ Couldn't read download folder {directory} to find the newest song: {e}. "
                     f"Treating it as empty - check the folder exists and is readable.")
            return None
        
        if newest_time is not None:
            return datetime.fromtimestamp(newest_time)
        return None
    
    def _get_existing_song_ids(self, directory: str) -> set:
        """Extract song IDs from filenames already in the download directory.
        Handles multiple filename formats:
        - title_XXXXXXXX.mp3 (8-char ID suffix)
        - title_FULL-UUID.mp3 (full UUID)
        - Any filename containing a UUID-like pattern
        """
        existing_ids = set()
        existing_id_prefixes = set()
        
        # UUID pattern: 8-4-4-4-12 hex chars
        uuid_pattern = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.IGNORECASE)
        # Short ID pattern: 8 hex-like chars at end of filename
        short_id_pattern = re.compile(r'_([0-9a-f]{8})\.mp3$', re.IGNORECASE)
        
        try:
            for filename in os.listdir(directory):
                if filename.lower().endswith('.mp3'):
                    # Try to find a full UUID in the filename
                    uuid_match = uuid_pattern.search(filename)
                    if uuid_match:
                        full_id = uuid_match.group(0)
                        existing_ids.add(full_id)
                        existing_id_prefixes.add(full_id[:8])
                        continue
                    
                    # Try to find an 8-char ID suffix
                    short_match = short_id_pattern.search(filename)
                    if short_match:
                        existing_id_prefixes.add(short_match.group(1).lower())
        except OSError as e:
            self.log(f"⚠️ Couldn't read download folder {directory} to find songs you already have: {e}. "
                     f"Already-downloaded songs may be downloaded again - check the folder exists and is readable.")
        
        return existing_ids, existing_id_prefixes
    
    def _filter_new_songs(self, songs: List[Dict], download_path: str) -> List[Dict]:
        """Filter songs to only include those not already downloaded.
        Uses two strategies:
        1. Match by song ID in filename (full UUID or 8-char prefix)
        2. Match by creation date (songs newer than newest file in folder)
        """
        # Strategy 1: Check which song IDs already exist as files
        existing_full_ids, existing_id_prefixes = self._get_existing_song_ids(download_path)
        
        if existing_full_ids or existing_id_prefixes:
            new_songs = []
            for song in songs:
                song_id = song.get('id', '')
                # Check full ID match
                if song_id in existing_full_ids:
                    continue
                # Check 8-char prefix match
                if song_id[:8].lower() in existing_id_prefixes:
                    continue
                new_songs.append(song)
            
            skipped = len(songs) - len(new_songs)
            if skipped > 0:
                self.log(f"📋 Skipping {skipped} songs already in folder (matched by ID)")
            return new_songs
        
        # Strategy 2: Fall back to date-based filtering if no ID matches found
        newest_date = self._get_newest_file_date(download_path)
        if newest_date:
            new_songs = []
            for song in songs:
                created_at = song.get('created_at', '')
                if created_at:
                    try:
                        # Parse ISO format date
                        if 'T' in created_at:
                            song_date = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
                            song_date_naive = song_date.replace(tzinfo=None)
                        else:
                            song_date_naive = datetime.strptime(created_at[:19], '%Y-%m-%d %H:%M:%S')
                        
                        if song_date_naive > newest_date:
                            new_songs.append(song)
                    except (ValueError, TypeError):
                        # Can't parse date, include it to be safe
                        new_songs.append(song)
                else:
                    new_songs.append(song)
            
            skipped = len(songs) - len(new_songs)
            if skipped > 0:
                self.log(f"📋 Skipping {skipped} songs older than {newest_date.strftime('%Y-%m-%d %H:%M')} (date-based)")
            return new_songs
        
        # No existing files at all, download everything
        return songs
    
    def sanitize_filename(self, name: str) -> str:
        """Sanitize a string to be used as a filename."""
        name = re.sub(r'[<>:"/\\|?*]', '', name)
        name = re.sub(r'\s+', ' ', name)
        name = name[:100].strip()
        return name if name else "untitled"
    
    def format_size(self, bytes_size: int) -> str:
        """Format bytes to human readable string."""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if bytes_size < 1024:
                return f"{bytes_size:.1f} {unit}"
            bytes_size /= 1024
        return f"{bytes_size:.1f} TB"
    
    def format_duration(self, seconds: float) -> str:
        """Format seconds to human readable duration."""
        if seconds < 60:
            return f"{int(seconds)}s"
        elif seconds < 3600:
            mins = int(seconds // 60)
            secs = int(seconds % 60)
            return f"{mins}m {secs}s"
        else:
            hours = int(seconds // 3600)
            mins = int((seconds % 3600) // 60)
            return f"{hours}h {mins}m"
    
    def estimate_file_size(self, duration_seconds: float, bitrate_kbps: int = 128) -> int:
        """Estimate file size based on duration and bitrate."""
        return int(duration_seconds * bitrate_kbps * 1000 / 8)
    
    def test_connection_speed(self) -> float:
        """Test download speed and return Mbps."""
        try:
            start_time = time.time()
            response = requests.get("https://www.google.com/images/branding/googlelogo/2x/googlelogo_color_272x92dp.png", 
                                   timeout=5)
            elapsed = time.time() - start_time
            size_bytes = len(response.content)
            speed_mbps = (size_bytes * 8 / 1_000_000) / elapsed
            return max(speed_mbps, 1)
        except:
            return 10
    
    def fetch_library(self):
        """Fetch the user's Suno library."""
        cookie = self.cookie_var.get().strip()
        if not cookie:
            messagebox.showerror("Error", "Please enter your Suno cookie first!")
            return
        
        self.fetch_btn.configure(state=tk.DISABLED, text="Fetching...")
        self.download_btn.configure(state=tk.DISABLED)
        
        for item in self.song_tree.get_children():
            self.song_tree.delete(item)
        self.songs = []
        
        threading.Thread(target=self._fetch_library_thread, args=(cookie,), daemon=True).start()
    
    def _fetch_library_thread(self, cookie: str):
        """Background thread for fetching library."""
        try:
            self.root.after(0, lambda: self.log("Connecting to Suno..."))
            
            # Create our direct API client
            try:
                self.api = SunoAPI(cookie=cookie)
                
                # Try Clerk auth to get a fresh token
                try:
                    self.root.after(0, lambda: self.log("Getting session ID from Clerk..."))
                    session_id = self.api.get_session_id()
                    self.root.after(0, lambda: self.log(f"✓ Session ID: {session_id[:20]}..."))
                    
                    self.root.after(0, lambda: self.log("Renewing auth token..."))
                    self.api.renew_token()
                    self.root.after(0, lambda: self.log("✓ Authenticated with fresh token!"))
                except Exception as clerk_err:
                    # Clerk auth failed - fall back to __session token from cookie
                    if self.api.current_token:
                        self.root.after(0, lambda: self.log(f"⚠️ Clerk auth failed: {clerk_err}"))
                        self.root.after(0, lambda: self.log("Using __session token from cookie as fallback..."))
                    else:
                        raise clerk_err
                    
            except Exception as e:
                self.root.after(0, lambda: self.log(f"❌ Failed to connect: {e}"))
                self.root.after(0, self._reset_fetch_button)
                return
            
            # Test connection speed
            self.root.after(0, lambda: self.log("Testing connection speed..."))
            self.estimated_speed_mbps = self.test_connection_speed()
            self.root.after(0, lambda: self.log(f"Estimated speed: {self.estimated_speed_mbps:.1f} Mbps"))
            
            # Fetch all songs
            self.root.after(0, lambda: self.log("Fetching your library (trying multiple endpoints)..."))
            
            try:
                self.songs = self.api.get_all_songs()
                self.root.after(0, lambda: self.log(f"✓ Found {len(self.songs)} songs!"))
            except Exception as e:
                self.root.after(0, lambda: self.log(f"❌ Failed to fetch songs: {e}"))
                self.root.after(0, lambda: self.log(traceback.format_exc()))
                self.root.after(0, self._reset_fetch_button)
                return
            
            if not self.songs:
                self.root.after(0, lambda: self.log("No songs found in your library."))
                self.root.after(0, self._reset_fetch_button)
                return
            
            # Calculate estimates
            total_duration = 0
            self.total_size_bytes = 0
            
            for song in self.songs:
                duration = song.get('metadata', {}).get('duration', 180)
                if duration is None:
                    duration = 180
                total_duration += duration
                self.total_size_bytes += self.estimate_file_size(duration)
            
            # Estimate download time
            bytes_per_second = (self.estimated_speed_mbps * 1_000_000) / 8 * 0.7
            estimated_seconds = self.total_size_bytes / bytes_per_second if bytes_per_second > 0 else 0
            
            # Update UI
            self.root.after(0, lambda: self._update_library_ui(estimated_seconds))
            
        except Exception as e:
            self.root.after(0, lambda: self.log(f"❌ Unexpected error: {e}"))
            self.root.after(0, lambda: self.log(traceback.format_exc()))
            self.root.after(0, self._reset_fetch_button)
    
    def _update_library_ui(self, estimated_seconds: float):
        """Update the UI with library information."""
        # Apply filter if "only new" is checked
        download_path = self.path_var.get().strip()
        if self.only_new_var.get() and download_path and os.path.isdir(download_path):
            filtered = self._filter_new_songs(self.songs, download_path)
            display_songs = filtered
            self.songs_count_var.set(f"{len(filtered)}/{len(self.songs)}")
            
            # Recalculate estimates for filtered songs only
            total_duration = 0
            filtered_size = 0
            for song in filtered:
                duration = song.get('metadata', {}).get('duration', 180)
                if duration is None:
                    duration = 180
                total_duration += duration
                filtered_size += self.estimate_file_size(duration)
            
            self.size_var.set(self.format_size(filtered_size))
            bytes_per_second = (self.estimated_speed_mbps * 1_000_000) / 8 * 0.7
            est_time = filtered_size / bytes_per_second if bytes_per_second > 0 else 0
            self.time_var.set(self.format_duration(est_time))
        else:
            display_songs = self.songs
            self.songs_count_var.set(str(len(self.songs)))
            self.size_var.set(self.format_size(self.total_size_bytes))
            self.time_var.set(self.format_duration(estimated_seconds))
        
        for song in display_songs:
            title = song.get('title', 'Untitled') or 'Untitled'
            created = song.get('created_at', '')
            if created and isinstance(created, str):
                created = created[:10]
            
            self.song_tree.insert('', tk.END, values=(title, created, 'Pending'))
        
        if self.only_new_var.get() and download_path:
            self.log(f"✅ Library loaded: {len(self.songs)} total songs, {len(display_songs)} new to download")
        else:
            self.log(f"✅ Library loaded: {len(self.songs)} songs, ~{self.format_size(self.total_size_bytes)}")
        self.log(f"📊 Estimated download time: {self.time_var.get()}")
        
        self.download_btn.configure(state=tk.NORMAL)
        self._reset_fetch_button()
    
    def _reset_fetch_button(self):
        """Reset the fetch button to its normal state."""
        self.fetch_btn.configure(state=tk.NORMAL, text="Fetch Library")
    
    def start_download(self):
        """Start downloading all songs."""
        if not self.songs:
            messagebox.showerror("Error", "Please fetch your library first!")
            return
        
        download_path = self.path_var.get().strip()
        if not download_path:
            messagebox.showerror("Error", "Please select a download location!")
            return
        
        os.makedirs(download_path, exist_ok=True)
        
        # Filter songs if "only new" is checked
        songs_to_download = self.songs
        if self.only_new_var.get():
            self.log(f"🔍 Checking download folder for existing songs...")
            existing_full, existing_prefix = self._get_existing_song_ids(download_path)
            self.log(f"   Found {len(existing_full)} full IDs, {len(existing_prefix)} ID prefixes in folder")
            newest = self._get_newest_file_date(download_path)
            if newest:
                self.log(f"   Newest file date: {newest.strftime('%Y-%m-%d %H:%M:%S')}")
            songs_to_download = self._filter_new_songs(self.songs, download_path)
            if not songs_to_download:
                messagebox.showinfo("Up to Date", 
                                   "All songs are already downloaded!\n"
                                   "No new songs to download.")
                return
            self.log(f"📥 Downloading {len(songs_to_download)} new songs "
                    f"(skipping {len(self.songs) - len(songs_to_download)} existing)")
        
        self.is_downloading = True
        self.stop_requested = False
        self.fetch_btn.configure(state=tk.DISABLED)
        self.download_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.NORMAL)
        
        self.download_thread = threading.Thread(
            target=self._download_thread, 
            args=(download_path, songs_to_download), 
            daemon=True
        )
        self.download_thread.start()
    
    def _download_thread(self, download_path: str, songs_to_download: List[Dict] = None):
        """Background thread for downloading songs."""
        if songs_to_download is None:
            songs_to_download = self.songs
        
        total = len(songs_to_download)
        completed = 0
        failed = 0
        start_time = time.time()
        
        self.root.after(0, lambda: self.log(f"Starting download of {total} songs..."))
        
        for i, song in enumerate(songs_to_download):
            if self.stop_requested:
                self.root.after(0, lambda: self.log("⏹️ Download stopped by user"))
                break
            
            title = song.get('title', 'Untitled') or 'Untitled'
            song_id = song.get('id', f'song_{i}')
            audio_url = song.get('audio_url')
            
            try:
                self.root.after(0, lambda t=title: self.progress_text_var.set(f"Downloading: {t}"))
                self.root.after(0, lambda idx=i: self._update_song_status(idx, 'Downloading...'))
                
                if audio_url:
                    response = requests.get(audio_url, stream=True, timeout=60)
                    response.raise_for_status()
                    
                    filename = f"{self.sanitize_filename(title)}_{song_id[:8]}.mp3"
                    filepath = os.path.join(download_path, filename)
                    
                    with open(filepath, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=8192):
                            if self.stop_requested:
                                break
                            f.write(chunk)
                    
                    if not self.stop_requested:
                        completed += 1
                        self.root.after(0, lambda idx=i: self._update_song_status(idx, '✅ Done'))
                else:
                    failed += 1
                    self.root.after(0, lambda t=title: self.log(f"⚠️ No audio URL for: {t}"))
                    self.root.after(0, lambda idx=i: self._update_song_status(idx, '⚠️ No URL'))
                
            except Exception as e:
                failed += 1
                self.root.after(0, lambda t=title, e=str(e): self.log(f"❌ Failed: {t} - {e}"))
                self.root.after(0, lambda idx=i: self._update_song_status(idx, '❌ Failed'))
            
            progress = ((i + 1) / total) * 100
            self.root.after(0, lambda p=progress: self.progress_var.set(p))
            self.root.after(0, lambda p=progress: self.percent_var.set(f"{p:.1f}%"))
            
            elapsed = time.time() - start_time
            if i > 0:
                per_song = elapsed / (i + 1)
                remaining = (total - i - 1) * per_song
                self.root.after(0, lambda r=remaining: self.eta_var.set(f"ETA: {self.format_duration(r)}"))
        
        elapsed_total = time.time() - start_time
        
        self.root.after(0, lambda: self.progress_text_var.set("Complete!"))
        self.root.after(0, lambda: self.eta_var.set(""))
        self.root.after(0, lambda c=completed, f=failed, t=elapsed_total: 
                       self.log(f"✅ Download complete! {c} succeeded, {f} failed in {self.format_duration(t)}"))
        
        self.root.after(0, self._reset_download_state)
    
    def _update_song_status(self, index: int, status: str):
        """Update the status of a song in the tree view."""
        children = self.song_tree.get_children()
        if index < len(children):
            item = children[index]
            values = self.song_tree.item(item, 'values')
            self.song_tree.item(item, values=(values[0], values[1], status))
            self.song_tree.see(item)
    
    def stop_download(self):
        """Request to stop the download."""
        self.stop_requested = True
        self.log("Stopping download...")
    
    def _reset_download_state(self):
        """Reset UI after download completes or stops."""
        self.is_downloading = False
        self.fetch_btn.configure(state=tk.NORMAL)
        self.download_btn.configure(state=tk.NORMAL)
        self.stop_btn.configure(state=tk.DISABLED)


def main():
    root = tk.Tk()
    app = SunoHelper(root)
    root.mainloop()


if __name__ == "__main__":
    main()
