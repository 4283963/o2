from typing import List, Optional, Set, Tuple
from app.config import settings


class CurrencyFilter:
    CNY_VARIANTS: Set[str] = {
        "CNY", "RMB", "人民币", "CNH",
        "cny", "rmb", "cnh",
        "¥", "￥", "元",
    }

    KNOWN_FOREIGN_CURRENCIES: Set[str] = {
        "USD", "EUR", "JPY", "GBP", "HKD", "AUD", "CAD", "SGD",
        "CHF", "SEK", "NOK", "DKK", "NZD", "TWD", "KRW", "RUB",
        "INR", "BRL", "ZAR", "MXN", "TRY", "IDR", "THB", "VND",
        "MYR", "PHP", "COP", "CLP", "PEN", "ARS", "SAR", "AED",
        "PLN", "CZK", "HUF", "ILS", "KZT", "UAH", "BYN", "KGS",
        "UZS", "TJS", "GEL", "AMD", "AZN", "MDL", "BGN", "RON",
        "MKD", "DZD", "TND", "MAD", "EGP", "NGN", "KES", "UGX",
        "TZS", "GHS", "XOF", "XAF", "BWP", "NAD", "ZWL", "BIF",
    }

    EXOTIC_CURRENCY_PATTERNS: Set[str] = {
        "XBT", "ETH", "USDT", "USDC", "BNB", "SOL",
        "MMK", "LAK", "KHR", "MNT", "NPR", "LKR",
        "AFN", "PKR", "BDT", "KYD", "BBD",
        "BSD", "BMD", "XCD", "ANG", "AWG", "HTG",
        "JMD", "TTD", "BZD", "GTQ", "HNL", "NIO",
        "CRC", "PAB", "BOP", "BOV", "CLF", "COU",
        "CDF", "STN", "SZL", "LSL", "MUR", "SCR",
        "MGA", "RWF", "KMF", "DJF", "SOS", "ERN",
    }

    JPY_CONTEXT_KEYWORDS: Set[str] = {"JPY", "日元", "日圆", "JP"}
    CNY_CONTEXT_KEYWORDS: Set[str] = {"CNY", "RMB", "人民币", "CNH", "元", "中国"}

    CURRENCY_SYMBOLS: dict = {
        "$": "USD",
        "€": "EUR",
        "£": "GBP",
        "₩": "KRW",
        "₽": "RUB",
        "₹": "INR",
        "R$": "BRL",
        "₺": "TRY",
        "₴": "UAH",
        "₸": "KZT",
        "₪": "ILS",
        "﷼": "SAR",
        "د.إ": "AED",
        "₦": "NGN",
        "KSh": "KES",
        "S": "SGD",
        "HK$": "HKD",
        "NT$": "TWD",
        "฿": "THB",
        "₫": "VND",
        "₱": "PHP",
        "RM": "MYR",
        "Rp": "IDR",
    }

    def __init__(self, allowed_currencies: Optional[List[str]] = None):
        self.allowed = allowed_currencies or settings.allowed_currencies
        self.allowed_lower = {c.upper() for c in self.allowed}

    def is_cny(self, currency: Optional[str]) -> bool:
        if not currency:
            return False

        currency_upper = currency.strip().upper()

        if currency_upper in self.allowed_lower:
            return True

        for variant in self.CNY_VARIANTS:
            if variant.upper() in currency_upper or currency_upper in variant.upper():
                return True

        return False

    def is_known_foreign_currency(self, currency: Optional[str]) -> bool:
        if not currency:
            return False

        currency_upper = currency.strip().upper()

        for fc in self.KNOWN_FOREIGN_CURRENCIES:
            if fc == currency_upper or fc in currency_upper:
                return True

        return False

    def is_exotic_currency(self, currency: Optional[str]) -> bool:
        if not currency:
            return False

        currency_upper = currency.strip().upper()

        for ec in self.EXOTIC_CURRENCY_PATTERNS:
            if ec == currency_upper or ec in currency_upper:
                return True

        return False

    def is_foreign_currency(self, currency: Optional[str]) -> bool:
        if not currency:
            return False

        currency_upper = currency.strip().upper()

        if self.is_known_foreign_currency(currency):
            return True

        if not self.is_cny(currency) and len(currency.strip()) > 0:
            return True

        return False

    def classify_currency(self, currency: Optional[str]) -> Tuple[str, Optional[str]]:
        if not currency or currency.strip() == "":
            return ("unknown", None)

        if self.is_cny(currency):
            return ("cny", "CNY")

        currency_upper = currency.strip().upper()

        if self.is_exotic_currency(currency):
            for ec in self.EXOTIC_CURRENCY_PATTERNS:
                if ec == currency_upper or ec in currency_upper:
                    return ("foreign_exotic", ec)
            return ("foreign_exotic", currency_upper)

        if self.is_known_foreign_currency(currency):
            for fc in self.KNOWN_FOREIGN_CURRENCIES:
                if fc == currency_upper or fc in currency_upper:
                    return ("foreign_known", fc)
            return ("foreign_known", currency_upper)

        return ("unrecognized", currency.strip().upper())

    def detect_currency(self, text: Optional[str]) -> Optional[str]:
        if not text:
            return None

        text_upper = text.upper()

        for cny_variant in self.CNY_VARIANTS:
            if cny_variant in ("¥", "￥", "元"):
                continue
            if cny_variant.upper() in text_upper:
                return "CNY"

        for fc in self.KNOWN_FOREIGN_CURRENCIES:
            if fc in text_upper:
                return fc

        for ec in self.EXOTIC_CURRENCY_PATTERNS:
            if ec in text_upper:
                return ec

        for symbol, code in self.CURRENCY_SYMBOLS.items():
            if symbol in text:
                return code

        if "¥" in text or "￥" in text:
            if any(kw in text for kw in ["JPY", "日元", "日圆", "JP"]):
                return "JPY"
            elif any(kw in text for kw in ["CNY", "RMB", "人民币", "CNH", "元", "中国"]):
                return "CNY"
            else:
                return "CNY"

        if "元" in text:
            if "欧元" not in text and "日元" not in text and "日圆" not in text and "加元" not in text and "澳元" not in text and "新元" not in text:
                return "CNY"

        return None

    def normalize_currency(self, currency: Optional[str]) -> str:
        if not currency:
            return "UNKNOWN"

        if self.is_cny(currency):
            return "CNY"

        currency_upper = currency.strip().upper()

        for fc in self.KNOWN_FOREIGN_CURRENCIES:
            if fc == currency_upper or fc in currency_upper:
                return fc

        for ec in self.EXOTIC_CURRENCY_PATTERNS:
            if ec == currency_upper or ec in currency_upper:
                return ec

        return currency_upper
