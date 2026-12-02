"""Exact EXP1 Vulkan library cohorts; static admission is not device acceptance."""
import hashlib

TARGETS = ('lib/libvulkan.so', 'lib64/libvulkan.so')
ORIGINAL = dict(zip(TARGETS, (
    '207da83accda91e74380dcc0011a5e8ddc9fa77f8c174d423d3f9dfa42a9dcff',
    '14dbbdbd1400c8817f0f14a6a02c9f113c3b13b9af4dfeb96e9617c18a9f9db7')))
PROFILE = dict(zip(TARGETS, (
    '25bba73a2adf0e856e5dfdebb809f765f870492c9b8bb8e81f931a438d1b69b7',
    '112214d78e2c81e55950a2a044aabd874fe7501c3395ba569b6f2b6ac5112818')))


def validate_pair(payloads, *, targets=None):
    selected = set(payloads if targets is None else targets).intersection(TARGETS)
    if not selected:
        return None
    if selected != set(TARGETS) or not set(TARGETS).issubset(payloads):
        raise ValueError('Cần đủ hai thư viện Vulkan cùng phiên bản; chưa ghi')
    actual = {name: hashlib.sha256(payloads[name]).hexdigest() for name in TARGETS}
    for label, pair in (('original-exp1', ORIGINAL), ('profile-exp1', PROFILE)):
        if actual == pair:
            return label
    raise ValueError('Hai thư viện Vulkan không khớp bộ đã kiểm tra; chưa ghi')


def validate_file(target, data):
    if target in TARGETS and hashlib.sha256(data).hexdigest() not in (ORIGINAL[target], PROFILE[target]):
        raise ValueError('Thư viện Vulkan không khớp bản đã kiểm tra; chưa ghi: ' + target)
