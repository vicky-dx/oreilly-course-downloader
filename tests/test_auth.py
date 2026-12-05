from unittest.mock import MagicMock, patch

import pytest

from oreilly_downloader.core.auth import (
    AuthService,
    ConsoleOtpHandler,
    HeadlessAutoLoginFailed,
    IdentityGenerator,
    IOtpHandler,
    acquire_ks_with_reauth,
    authenticate_session,
    has_subscription_wall,
)
from oreilly_downloader.core.config import DownloaderConfig


@pytest.fixture
def mock_auth():
    auth = MagicMock(spec=AuthService)
    auth.driver = MagicMock()
    return auth

def test_authenticate_session_already_logged_in_credentials(mock_auth):
    config = DownloaderConfig(
        url="https://learning.oreilly.com/course/test-course/123/",
        email="test@example.com",
        password="password",
        headless=True
    )
    mock_auth.is_logged_in.return_value = True
    
    assert authenticate_session(mock_auth, config) is True
    # Verify pre-check bypass avoids calling auth.login
    mock_auth.login.assert_not_called()

def test_authenticate_session_credentials_headless_failure(mock_auth):
    config = DownloaderConfig(
        url="https://learning.oreilly.com/course/test-course/123/",
        email="test@example.com",
        password="password",
        headless=True
    )
    mock_auth.is_logged_in.return_value = False
    mock_auth.login.return_value = False
    
    with pytest.raises(HeadlessAutoLoginFailed):
        authenticate_session(mock_auth, config)
    
    mock_auth.login.assert_called_once_with("test@example.com", "password", skip_precheck=True)

@patch("oreilly_downloader.core.auth._run_manual_login_fallback")
def test_authenticate_session_credentials_headed_manual_fallback(mock_fallback, mock_auth):
    config = DownloaderConfig(
        url="https://learning.oreilly.com/course/test-course/123/",
        email="test@example.com",
        password="password",
        headless=False
    )
    mock_auth.is_logged_in.return_value = False
    mock_auth.login.return_value = False
    mock_fallback.return_value = True
    
    assert authenticate_session(mock_auth, config) is True
    mock_fallback.assert_called_once()

@patch("oreilly_downloader.core.auth._run_manual_login_fallback")
def test_authenticate_session_manual_login(mock_fallback, mock_auth, tmp_path):
    config = DownloaderConfig(
        url=None,
        manual_login=True,
        output_dir=str(tmp_path)
    )
    mock_fallback.return_value = True
    
    assert authenticate_session(mock_auth, config) is False
    mock_fallback.assert_called_once()


def test_identity_generator():
    first, last = IdentityGenerator.generate_name()
    assert len(first) >= 2
    assert len(last) >= 2
    pwd = IdentityGenerator.generate_password()
    assert len(pwd) >= 12
    assert any(c.isupper() for c in pwd)
    assert any(c.islower() for c in pwd)
    assert any(c.isdigit() for c in pwd)
    assert any(c in "!@#$%^&*" for c in pwd)


def test_console_otp_handler_prompts():
    handler = ConsoleOtpHandler()
    with patch("builtins.input", return_value="123456"):
        assert handler.prompt_otp() == "123456"

    with patch("builtins.input", return_value=""):
        handler.prompt_manual_login()


def test_auth_service_custom_otp_handler():
    mock_driver = MagicMock()
    custom_handler = MagicMock(spec=IOtpHandler)
    service = AuthService(mock_driver, otp_handler=custom_handler)
    assert service.otp_handler == custom_handler


def test_auth_service_logout_clears_cookies_and_navigates():
    mock_driver = MagicMock()
    del mock_driver.driver
    service = AuthService(mock_driver)

    service.logout()

    mock_driver.navigation.to.assert_called_once_with("https://learning.oreilly.com/accounts/logout/")
    mock_driver.cookies.clear.assert_called_once()


def test_acquire_ks_with_reauth_returns_immediately_when_valid(mock_auth):
    config = DownloaderConfig(url="https://learning.oreilly.com/course/test/123/")
    mock_auth.get_ks.return_value = "valid-ks-token"

    ks = acquire_ks_with_reauth(mock_auth, config)

    assert ks == "valid-ks-token"
    mock_auth.logout.assert_not_called()


def test_acquire_ks_with_reauth_logs_out_and_refreshes_cookies_on_failure(mock_auth):
    import requests

    config = DownloaderConfig(
        url="https://learning.oreilly.com/library/view/-/9781803244884/",
        email="user@example.com",
        password="secret",
    )
    mock_auth.get_ks.side_effect = [None, "fresh-ks-token"]
    mock_auth.driver.cookies.get_all.return_value = [{"name": "orm-jwt", "value": "new-jwt"}]

    session = requests.Session()
    session.cookies.set("orm-jwt", "stale-jwt")

    reauth_handler = MagicMock(return_value=True)
    ks = acquire_ks_with_reauth(mock_auth, config, session=session, reauth_handler=reauth_handler)

    assert ks == "fresh-ks-token"
    mock_auth.logout.assert_called_once()
    reauth_handler.assert_called_once()
    assert mock_auth.get_ks.call_count == 2
    assert session.cookies.get("orm-jwt") == "new-jwt"


def test_acquire_ks_with_reauth_returns_none_when_reauth_fails(mock_auth):
    config = DownloaderConfig(url="https://learning.oreilly.com/course/test/123/")
    mock_auth.get_ks.return_value = None
    reauth_handler = MagicMock(return_value=False)

    ks = acquire_ks_with_reauth(mock_auth, config, reauth_handler=reauth_handler)

    assert ks is None
    mock_auth.logout.assert_called_once()
    reauth_handler.assert_called_once()
    mock_auth.get_ks.assert_called_once()


def test_orchestrator_reauthenticates_when_ks_fails_and_succeeds(tmp_path):
    from oreilly_downloader.core.orchestrator import CourseOrchestrator

    url = "https://learning.oreilly.com/library/view/-/9781803244884/"
    config = DownloaderConfig(url=url, output_dir=str(tmp_path), headless=True)

    mock_driver = MagicMock()
    del mock_driver.driver
    mock_driver.navigation.url = "https://learning.oreilly.com/home/"
    mock_driver.cookies.get_all.side_effect = [
        [{"name": "sessionid", "value": "stale"}],
        [{"name": "sessionid", "value": "fresh"}],
        [{"name": "sessionid", "value": "fresh"}],
    ]

    mock_bm = MagicMock()
    mock_bm.start.return_value = mock_driver

    mock_auth = MagicMock(spec=AuthService)
    mock_auth.driver = mock_driver
    mock_auth.get_ks.side_effect = [None, "fresh-ks-123"]
    auth_handler = MagicMock(return_value=True)

    with patch("oreilly_downloader.core.orchestrator.SanityUtils.get_ffmpeg_path", return_value="ffmpeg"), \
         patch("oreilly_downloader.core.orchestrator.BookDownloaderService") as mock_book_cls, \
         patch("oreilly_downloader.core.strategies.BookStrategy.can_handle", return_value=True):
        mock_book_cls.return_value.download_book.return_value = True

        orch = CourseOrchestrator(
            config=config,
            browser_factory_create=lambda **kw: mock_bm,
            auth_service_cls=lambda d: mock_auth,
            auth_handler=auth_handler,
        )
        assert orch.execute() is True

    mock_auth.logout.assert_called_once()
    assert auth_handler.call_count == 2
    assert mock_auth.get_ks.call_count == 2


def test_acquire_ks_with_reauth_skips_double_login_after_fresh_login(mock_auth):
    config = DownloaderConfig(url="https://learning.oreilly.com/course/test/123/")
    mock_auth.fresh_login_performed = True
    mock_auth.get_ks.return_value = None

    ks = acquire_ks_with_reauth(mock_auth, config)

    assert ks is None
    mock_auth.logout.assert_not_called()
    mock_auth.get_ks.assert_called_once()


def test_has_subscription_wall_detects_403_message():
    from oreilly_downloader.core.selectors import AccessSelectors

    mock_driver = MagicMock()
    paywall_el = MagicMock()
    paywall_el.is_displayed.return_value = True
    mock_driver.find_elements.return_value = [paywall_el]

    assert has_subscription_wall(mock_driver) is True
    mock_driver.find_elements.assert_called_once_with(AccessSelectors.SUBSCRIPTION_REQUIRED)

    paywall_el.is_displayed.return_value = False
    assert has_subscription_wall(mock_driver) is False
    mock_driver.find_elements.return_value = []
    assert has_subscription_wall(mock_driver) is False


def test_orchestrator_aborts_when_subscription_wall_detected(tmp_path):
    from oreilly_downloader.core.orchestrator import CourseOrchestrator

    url = "https://learning.oreilly.com/library/view/-/9781803244884/"
    config = DownloaderConfig(url=url, output_dir=str(tmp_path), headless=True)

    mock_driver = MagicMock()
    del mock_driver.driver
    mock_driver.navigation.url = url
    mock_driver.cookies.get_all.return_value = []
    paywall_el = MagicMock()
    paywall_el.is_displayed.return_value = True
    mock_driver.find_elements.return_value = [paywall_el]

    mock_bm = MagicMock()
    mock_bm.start.return_value = mock_driver

    mock_auth = MagicMock(spec=AuthService)
    mock_auth.driver = mock_driver
    mock_auth.fresh_login_performed = True
    mock_auth.get_ks.return_value = None

    with patch("oreilly_downloader.core.orchestrator.SanityUtils.get_ffmpeg_path", return_value="ffmpeg"):
        orch = CourseOrchestrator(
            config=config,
            browser_factory_create=lambda **kw: mock_bm,
            auth_service_cls=lambda d: mock_auth,
            auth_handler=lambda d, a, c: True,
        )
        assert orch.execute() is False

    mock_auth.logout.assert_not_called()


def test_acquire_ks_with_reauth_skips_logout_when_no_credentials(mock_auth, tmp_path):
    config = DownloaderConfig(
        url="https://learning.oreilly.com/library/view/-/9781803244884/",
        output_dir=str(tmp_path),
    )
    mock_auth.get_ks.return_value = None

    ks = acquire_ks_with_reauth(mock_auth, config)

    assert ks is None
    mock_auth.logout.assert_not_called()


def test_acquire_ks_with_reauth_forces_relogin_even_if_is_logged_in_true(tmp_path):
    mock_driver = MagicMock()
    del mock_driver.driver
    mock_driver.cookies.get_all.return_value = [{"name": "sessionid", "value": "fresh"}]

    auth = AuthService(mock_driver)
    auth.is_logged_in = MagicMock(return_value=True)
    auth.login = MagicMock(return_value=True)
    auth.get_ks = MagicMock(side_effect=[None, "fresh-ks-forced"])

    config = DownloaderConfig(
        url="https://learning.oreilly.com/library/view/-/9781803244884/",
        output_dir=str(tmp_path),
        email="user@example.com",
        password="secret",
    )

    ks = acquire_ks_with_reauth(auth, config)

    assert ks == "fresh-ks-forced"
    auth.login.assert_called_once_with("user@example.com", "secret", skip_precheck=True)
    assert auth.get_ks.call_count == 2




