"""Match requested properties to observed Bionic API values in the Probe process."""
from .otistx_native_observations import review_native


def readings(sample,group,matcher):
    review=review_native(sample,0)
    if not review['context'].get('profile_properties_complete'):return None
    if any('invalid or duplicate property name' in issue for issue in review['issues']):return None
    values={}
    for row in review['rows']:
        key=row.get('key','')
        if not key.startswith('native.property.'):continue
        name=key[len('native.property.'):]
        vendor=name.startswith(('ro.vendor.','ro.odm.','ro.vendor_dlkm.','ro.product.vendor.','ro.product.odm.','ro.product.vendor_dlkm.'))
        system=name.startswith(('ro.build.','ro.product.','ro.system.','ro.system_ext.','ro.bootimage.')) or name in ('ro.bootloader','ro.secure','ro.debuggable','ro.treble.enabled')
        if (group=='vendor' and not vendor) or (group=='main' and (vendor or not system)):continue
        matched=name==matcher[:-1] if matcher.startswith(('ro.','pchanger.')) else name.endswith(matcher[:-1])
        if not matched:continue
        if (row.get('source')!='__system_property_read_callback' or row.get('layer')!='NATIVE_APP' or
            row.get('status')!='OBSERVED' or type(row.get('errno')) is not int or row.get('errno')!=0 or row.get('truncated') is not False or not isinstance(row.get('value'),str)):
            return None
        values[name]=row['value']
    return values or None
