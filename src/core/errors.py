"""异常体系：core 内部统一抛出 CfmError 的子类。"""

from __future__ import annotations


class CfmError(Exception):
    """所有业务异常的基类。"""


class ConfigError(CfmError):
    """配置或参数不合法。"""


class CodeError(CfmError):
    """编号格式非法。"""


class CryptoError(CfmError):
    """密码错误或加解密失败。"""


class ManifestError(CfmError):
    """清单读写或格式错误。"""


class PackError(CfmError):
    """打包或解包失败。"""


class IntegrityError(CfmError):
    """完整性校验失败（SHA256 不一致等）。"""


class OperationCancelled(CfmError):
    """用户主动取消。"""
