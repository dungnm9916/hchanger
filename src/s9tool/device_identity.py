"""Shared S9 recognition, independent of the model displayed by a changed ROM."""
import re


IDENTITY_PROPERTIES = ('ro.bootloader', 'ro.boot.bootloader',
    'ro.product.vendor.device', 'ro.product.device', 'ro.twrp.version',
    'ro.boot.hardware', 'ro.build.version.sdk', 'org.elixir.version.display','ro.bootmode')
# Read-only, bounded, no root request or recovery transition during discovery.
KERNEL_IDENTITY_COMMAND = (
    'for p in /proc/device-tree/model /proc/device-tree/compatible '
    '/sys/firmware/devicetree/base/model /sys/firmware/devicetree/base/compatible '
    '/proc/cmdline; do '
    'if [ -r "$p" ]; then head -c 4096 "$p" 2>/dev/null; printf "\\n"; fi; done'
)


def _firmware(value):
    return bool(re.fullmatch(r'G960[FN][A-Z0-9]+', value.strip().upper()))


def rom_identity_candidate(properties):
    """SoC/API permit a read-only receipt check, never admission by themselves."""
    display=properties.get('org.elixir.version.display','').strip()
    # Distributor prefixes and optional port labels vary (ProjectElixir,
    # OtisTX_Elixir, ...). Only the same Elixir 2.0 / starlte / 12.1 / EXP1
    # family is eligible for the independent, pinned library check below.
    family=(len(display)<=256 and bool(re.fullmatch(
        r'(?:[A-Za-z0-9]+[-_])*[A-Za-z0-9]*Elixir[-_]2\.0[-_]'
        r'starlte[-_]12\.1(?:[-_][A-Za-z0-9.]+)*[-_]EXP1',
        display,re.I)))
    return (properties.get('ro.boot.hardware') == 'samsungexynos9810'
        and properties.get('ro.build.version.sdk') == '32'
        and (not display or family))


def rom_identity_hashes():
    from .rom_compatibility import identity_hashes
    return identity_hashes()


def rom_identity_command():
    return 'sha256sum ' + ' '.join(rom_identity_hashes())


def rom_identity_matches(output):
    from .rom_compatibility import parse_identity_receipt,parse_shared_snapshot_receipt
    return (parse_identity_receipt(output) is not None or
            parse_shared_snapshot_receipt(output) is not None)


def identify_s9(properties, kernel='', rom_receipt=''):
    """Do not accept a marketing model or Exynos 9810 alone (also used by S9+)."""
    # Kernel evidence takes precedence if available: even bootloader properties
    # may have been rewritten by Pchanger's .bootloader= matcher.
    for value in re.findall(r'(?:^|\s)androidboot\.bootloader=([^\s]+)', kernel):
        if _firmware(value):
            return True, 'Bootloader S9 Exynos từ kernel'
        if re.fullmatch(r'[GN][0-9]{3}[A-Z0-9]+', value.upper()):
            return False, 'Bootloader trong kernel thuộc thiết bị khác: ' + value
    if re.search(r'(?<![a-z0-9])star2lte(?:xx)?(?![a-z0-9])', kernel.lower()):
        return False, 'Device tree thuộc S9+ (star2lte), không phải S9 starlte'
    if re.search(r'(?<![a-z0-9])starlte(?:xx)?(?![a-z0-9])', kernel.lower()):
        return True, 'Device tree của S9 Exynos (starlte)'
    canonical = properties.get('ro.bootloader', '').strip()
    if _firmware(canonical):
        return True, 'Bootloader S9 Exynos: ' + canonical
    # Conflicting property values require kernel evidence rather than trusting
    # an arbitrary changed product name. Discovery/inspect try that next.
    if re.fullmatch(r'[GN][0-9]{3}[A-Z0-9]+', canonical.upper()):
        return False, 'Bootloader thuộc thiết bị khác: ' + canonical
    bootloader = properties.get('ro.boot.bootloader', '').strip()
    if _firmware(bootloader):
        return True, 'Bootloader S9 Exynos: ' + bootloader
    if re.fullmatch(r'[GN][0-9]{3}[A-Z0-9]+', bootloader.upper()):
        return False, 'Bootloader thuộc thiết bị khác: ' + bootloader
    for name in ('ro.product.vendor.device', 'ro.product.device'):
        if properties.get(name) in ('starlte', 'starltexx'):
            return True, 'Mã thiết bị S9 Exynos (starlte)'
    if rom_identity_candidate(properties):
        if rom_identity_matches(rom_receipt):
            return True, 'S9 EXP1 · xác minh từ thư viện ROM (đủ bộ 8 thành phần)'
        return False, ('Máy báo Exynos 9810/API 32, nhưng chưa xác minh được '
            'đủ bộ 8 thư viện ROM tương thích. Có thể thiếu quyền đọc, cập nhật engine '
            'chưa đồng bộ hoặc thư viện khác bản hỗ trợ; chưa cho phép ghi. '
            'Không cần Restore vì lần dừng này.')
    return False, ('Chưa xác minh được S9 Exynos từ bootloader/device tree. '
        'Tên model có thể đã được đổi; bấm Reload Devices để đọc lại. '
        'Không cần Restore chỉ vì nút Change đang khóa.')


def change_disabled_reason(data):
    if not data:
        return 'Chọn một điện thoại trong danh sách bên trái.'
    state = data.get('state')
    if state == 'unauthorized':
        return 'Mở khóa điện thoại và chọn “Cho phép gỡ lỗi USB”.'
    if state == 'offline':
        return 'Thiết bị offline. Kiểm tra cáp USB rồi bấm Reload Devices.'
    if state not in ('device', 'recovery'):
        return 'Đợi điện thoại kết nối lại rồi bấm Reload Devices.'
    if data.get('emulator'):
        return 'Change chỉ hỗ trợ điện thoại S9 Exynos thật.'
    if not data.get('supported'):
        return data.get('support_reason') or 'Chưa xác minh được thiết bị là S9 Exynos được hỗ trợ.'
    return ''
