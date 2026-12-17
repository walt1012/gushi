"""自定义异常类，将错误消息集中管理，避免在 raise 处硬编码长消息。"""


class DigestError(Exception):
    """消息构建基础异常。"""


class NoIPv4Ranges(DigestError):
    """GitHub Meta 返回无可用 IPv4 范围。"""

    def __init__(self) -> None:
        super().__init__("GitHub Meta returned no IPv4 ranges.")


class InvalidListFormat(DigestError):
    """JSON 列表格式不正确。"""

    def __init__(self, path_name: str) -> None:
        super().__init__(f"{path_name} must contain a JSON array of objects")


class InvalidParagraphs(DigestError):
    """paragraphs 字段不是非空字符串数组。"""

    def __init__(self) -> None:
        super().__init__("paragraphs must be an array of non-empty strings")


class MissingRequiredFields(DigestError):
    """缺少标题、来源或正文。"""

    def __init__(self) -> None:
        super().__init__("A headline, source, and verified story text are required")


class InvalidUrl(DigestError):
    """缺少有效的 HTTPS 原文链接。"""

    def __init__(self) -> None:
        super().__init__("An HTTPS link to the original report is required")


class InvalidCancelled(DigestError):
    """cancelled 字段不是布尔值。"""

    def __init__(self) -> None:
        super().__init__("cancelled must be true or false")


class InvalidLead(DigestError):
    """lead 字段不是布尔值。"""

    def __init__(self) -> None:
        super().__init__("lead must be true or false")
