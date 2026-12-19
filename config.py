import requests
from requests.adapters import HTTPAdapter
from typing import Any, Dict
from urllib3.util.retry import Retry


class ZoommerAPI:
    BASE_URL = "https://zoommer.ge"
    API_URL = "https://zoommer.ge/api/proxy/v1/Products/v3"
    TIMEOUT = 15

    def __init__(self):
        self.session = requests.Session()
        # Повторяем запрос при временных сбоях сети и сервера
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            raise_on_status=False,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self._init_session()

    def _init_session(self):
        try:
            self.session.get(self.BASE_URL, timeout=self.TIMEOUT)
            token = self.session.cookies.get("zoommer-access_token")

            self.session.headers.update(
                {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Referer": "https://zoommer.ge/en",
                    "Accept": "application/json",
                }
            )

            if token:
                self.session.headers.update({"Authorization": f"Bearer {token}"})
        except requests.RequestException as e:
            print(f"Connection Error: {e}")

    def get_products(self, params: Dict[str, Any]) -> Any:
        response = self.session.get(
            self.API_URL, params=params, timeout=self.TIMEOUT
        )
        if response.status_code == 401:
            # Токен истёк: получаем новый и повторяем запрос один раз
            self.session.cookies.clear()
            self.session.headers.pop("Authorization", None)
            self._init_session()
            response = self.session.get(
                self.API_URL, params=params, timeout=self.TIMEOUT
            )
        response.raise_for_status()
        return response.json()
