"""verbose_proxy_logger 스텁 — 호출만 받고 아무것도 하지 않는다."""


class _NullLogger:
    def warning(self, *a, **k):
        pass

    def info(self, *a, **k):
        pass

    def debug(self, *a, **k):
        pass

    def error(self, *a, **k):
        pass


verbose_proxy_logger = _NullLogger()
