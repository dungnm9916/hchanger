"""Evidence-based acceptance. Missing evidence is never a passing criterion."""
from __future__ import annotations
import hashlib
import html
import json
import re
from pathlib import Path
from .storage import write_json

CRITERIA=(('reference','Độ chính xác của hồ sơ'),('transition','Chuyển hồ sơ A → B'),
 ('toggles','Tùy chọn bật/tắt'),('surfaces','Thông tin qua ứng dụng và native'),
 ('region','SIM và vùng'),('hardware_views','RAM, màn hình, GPU'),
 ('recovery','Khôi phục sau lỗi'),('reboot','Độ bền sau reboot'),
 ('completion','Báo hoàn tất'),('stability','Tính ổn định'))


def failure_summary(report):
    titles=dict(CRITERIA)
    lines=['Mục kiểm tra không đạt: '+', '.join(titles.get(k,k) for k in report.get('failed',[]))] if report.get('failed') else []
    checks=[]
    for row in report.get('criteria',{}).values():
        checks.extend(row.get('checks',[]));checks.extend(row.get('property_mismatches',[]))
        gpu=row.get('gpu_evidence',{});checks.extend(gpu.get('checks',[]));checks.extend(gpu.get('gles1',{}).get('checks',[]))
    seen=set()
    for c in checks:
        key=c.get('key','')
        if c.get('status')!='different' or key in seen:continue
        seen.add(key)
        detail=''
        if key.startswith(('build.','gpu.','display.','memory.','cpu.','ro.product.','ro.board.','ro.soc.')):
            detail=' · yêu cầu '+str(c.get('expected'))[:120]+' · thực tế '+str(c.get('observed'))[:120]
        lines.append('Không khớp: '+key+detail)
        if len(seen)>=8:break
    return lines
REFERENCE_FIELDS=('brand','manufacturer','model','product','device','fingerprint','id','incremental','release','sdk','security_patch')


def pending_details(report,probe):
    """Carry missing evidence into the completion message, without changing QA status."""
    unverified=list(dict.fromkeys(c['key'] for c in probe.get('checks',[])
        if c.get('status')=='unverified' and isinstance(c.get('key'),str)))
    details=[]
    for key in report.get('pending',[]):
        row=report.get('criteria',{}).get(key,{})
        reason={
            'reference':'Chưa có bộ tham chiếu OEM đầy đủ kèm URL và hash.',
            'surfaces':'Chưa chứng nhận các đường đọc native ngoài phạm vi Probe đã đo.',
            'recovery':('Đã Restore thông thường, đọc lại tệp và xác minh boot đúng profile. Chưa kiểm chứng phục hồi sau sự cố hoặc Safe Mode.'
                if row.get('normal_restore_verified') else 'Chưa thử Restore thực tế sau lỗi; kiểm tra snapshot/hash chưa thay thế phép thử này.'),
            'reboot':'Chưa reboot thêm một lần và đo lại cùng profile sau Change.',
            'stability':'Chưa có kết quả thủ công gắn với profile/lần boot cho cảm ứng, Wi-Fi, SIM và âm thanh.',
        }.get(key,row.get('reason') if isinstance(row.get('reason'),str) else 'Chưa đủ bằng chứng; xem báo cáo.')
        if key=='surfaces':
            if unverified:
                labels={'date':'ngày build','utc':'thời gian UTC','fingerprint':'fingerprint','id':'Build ID',
                    'tags':'build tags','type':'kiểu build','incremental':'số bản build','release':'phiên bản Android',
                    'brand':'brand','device':'device','manufacturer':'hãng','model':'model','name':'tên sản phẩm',
                    'product':'product','user':'tài khoản build','flavor':'flavor','description':'mô tả build',
                    'bootloader':'bootloader','PDA':'PDA','secure':'secure','debuggable':'debuggable','ro.treble.enabled':'Treble'}
                groups={}
                for field in unverified:
                    prefix=next((p for p in ('pchanger.main.','pchanger.vendor.') if field.startswith(p)),None)
                    group={'pchanger.main.':'Hệ thống','pchanger.vendor.':'Vendor'}.get(prefix,'API khác')
                    name=field[len(prefix):].strip('.=') if prefix else field
                    groups.setdefault(group,[]).append(labels.get(name,name))
                reason+=f' Còn {len(unverified)} phép đối chiếu chưa xác minh riêng tác dụng của từng cấu hình: '+ '; '.join(
                    group+f' ({len(fields)}): '+', '.join(fields) for group,fields in groups.items())+'.'
            omitted=row.get('missing_requested_checks',[])
            if omitted:reason+=' Chưa có phép đo yêu cầu: '+', '.join(omitted)+'.'
        if key=='stability':
            manual=row.get('manual') or {}
            missing=[title for field,title in (('touch','cảm ứng'),('wifi','Wi-Fi'),('sim','SIM'),('sound','âm thanh')) if manual.get(field)!='passed']
            reason='Chưa có kết quả thủ công gắn với profile/lần boot cho '+', '.join(missing)+'.' if missing else 'Chưa xác minh đủ trạng thái boot và tiến trình hệ thống.'
        details.append({'key':key,'title':row.get('title',dict(CRITERIA).get(key,key)),'reason':reason,
                        **({'unverified_checks':unverified} if key=='surfaces' else {})})
    return details


def validate_reference(ref):
    if not isinstance(ref,dict) or set(ref)!={'source_url','facts','facts_sha256'}:raise ValueError('Nguồn đối chiếu cần source_url/facts/facts_sha256')
    if not isinstance(ref['source_url'],str) or not re.fullmatch(r'https://[^\s]{1,1800}',ref['source_url']):raise ValueError('Nguồn đối chiếu cần URL HTTPS')
    if not isinstance(ref['facts'],dict) or set(ref['facts'])-set(REFERENCE_FIELDS):raise ValueError('Trường tham chiếu không hợp lệ')
    if any(not isinstance(v,str) or not v or len(v)>512 or any(c in v for c in '\r\n\0') for v in ref['facts'].values()):raise ValueError('Giá trị nguồn đối chiếu không hợp lệ')
    expected=hashlib.sha256(json.dumps(ref['facts'],sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    if ref['facts_sha256']!=expected:raise ValueError('SHA-256 dữ liệu tham chiếu không khớp')
    return ref


def reference_review(profile):
    build=dict(profile.get('build',{}));main=profile.get('pchanger',{}).get('main',{})
    for field,matcher in (('id','.id='),('incremental','.incremental='),('release','.release=')):
        if field not in build and matcher in main:build[field]=main[matcher]
    if profile.get('build'):build.setdefault('sdk','32')
    fingerprint=re.fullmatch(r'([^/]+)/([^/]+)/([^:]+):([^/]+)/([^/]+)/([^:]+):([^/]+)/([^/]+)',build.get('fingerprint',''))
    if fingerprint:
        conflicts=[key for index,key in enumerate(('brand','product','device','release','id','incremental'))
                   if key in build and build[key]!=fingerprint[index+1]]
        if conflicts:return {'status':'failed','reason':'Fingerprint mâu thuẫn các trường Build','conflicts':conflicts}
    ref=profile.get('reference_evidence')
    if not ref:return {'status':'pending','reason':'Chưa có bộ tham chiếu đầy đủ kèm URL và SHA-256; không chứng nhận firmware OEM',
                       'missing':list(REFERENCE_FIELDS),'generated':bool(profile.get('pchanger',{}).get('randomize_build'))}
    validate_reference(ref)
    missing=[key for key in REFERENCE_FIELDS if key not in ref['facts'] or key not in build]
    different=[{'key':key,'expected':value,'observed':build.get(key)} for key,value in ref['facts'].items() if build.get(key)!=value]
    return {'status':'failed' if different else 'pending' if missing else 'passed',
        'scope':'matches-user-supplied-source-facts; URL authority not independently authenticated',
        'source_url':ref['source_url'],'facts_sha256':ref['facts_sha256'],'missing':missing,'different':different}


def feature_contract(profile):
    ext=profile.get('extended',{});legacy=profile.get('legacy',{})
    rows=[]
    for group in ('cpu','memory','display','kernel','gps','step','install'):
        enabled=ext.get(group+'.enabled')=='true'
        rows.append({'feature':group,'extended_enabled':enabled,
            'disabled_policy':'new Extended override disabled; does not restore previous profile',
            'legacy_enabled':bool(legacy.get('kernel')) if group=='kernel' else
                bool(set(legacy.get('values',{}))&{'lat','lon','realtime'}) if group=='gps' else False})
    return rows


def collect_native(adb,serial):
    # Read-only, bounded outputs. This is the native ADB shell surface, not an
    # attestation about all native code inside third-party apps.
    commands={'boot_id':'cat /proc/sys/kernel/random/boot_id','uptime':'cat /proc/uptime',
        'kernel':'uname -a','cpuinfo':'cat /proc/cpuinfo','meminfo':'cat /proc/meminfo',
        'possible':'cat /sys/devices/system/cpu/possible','display_size':'wm size',
        'display_density':'wm density','boot_complete':'getprop sys.boot_completed',
        'system_server':'pidof system_server','wifi':'cmd wifi status','gpu':'dumpsys SurfaceFlinger'}
    result={'serial':serial,'scope':'adb-native-shell-not-native-app-attestation','readings':{},'errors':{}}
    for key,command in commands.items():
        try:
            value=adb.shell(serial,command,timeout=15)
            if not isinstance(value,str) or not value.strip():raise ValueError('empty result')
            result['readings'][key]=value[:32768]
        except Exception as exc:result['errors'][key]=str(exc)[:500]
    return result


def _measured(checks,prefixes,*,required=False):
    selected=[c for c in checks if any(c.get('key','').startswith(p) for p in prefixes)]
    return {'status':'failed' if any(c.get('status')=='different' for c in selected) else
        'pending' if required and not selected or any(c.get('status')!='match' for c in selected) else 'passed',
        'checks':selected}


def _es1_expected_version(logical,observed):
    """Project a driver label, never promote the observed ES1 API version."""
    if not isinstance(logical,str) or not isinstance(observed,str) or len(logical)>1056:return None
    prefixes=('OpenGL ES 2.0 ','OpenGL ES 3.0 ','OpenGL ES 3.1 ','OpenGL ES 3.2 ',
        'OpenGL ES-CM 1.0 ','OpenGL ES-CM 1.1 ','OpenGL ES-CL 1.0 ','OpenGL ES-CL 1.1 ')
    label=next((logical[len(p):] for p in prefixes if logical.startswith(p)),None)
    if not label or len(label)>1024 or label[0]==' ' or label[-1]==' ' or any(not 32<=ord(c)<=126 for c in label):return None
    api=re.match(r'^(OpenGL ES-(?:CM|CL) 1\.[01])(?: |$)',observed)
    return api[1]+' '+label if api else None


def gpu_es1_quality(profile,samples,boot_id):
    from .otistx_gpu_observations import review_gpu
    requested={k:profile.get('identity',{}).get('gpu.'+k) for k in ('vendor','renderer','version')
        if 'gpu.'+k in profile.get('identity',{})}
    result={'status':'not-requested','scope':'sampled Java GLES10/GLES20 in ES1 context and JNI direct GLES1 only',
        'version_policy':'DERIVED_LOGICAL_DRIVER_LABEL_WITH_OBSERVED_ES1_API_PREFIX',
        'version_reference_authenticity':'NOT_VERIFIED','generation_verification':'NOT_VERIFIED',
        'all_apps_verification':'NOT_VERIFIED','checks':[],'samples':[]}
    if not requested:return result
    if not isinstance(samples,list) or len(samples)!=2:
        result.update(status='pending',reason='Exactly two Probe samples required');return result
    for index,s in enumerate(samples):
        if not isinstance(s,dict):s={}
        reasons=[]
        boot=s.get('bootId')
        if not isinstance(boot_id,str) or not boot_id.strip() or boot!=boot_id.strip() or s.get('bootIdAfter')!=boot:
            reasons.append('missing or inconsistent boot binding')
        if 'provenance' in s and (not isinstance(s['provenance'],dict) or s['provenance'].get('boot_id')!=boot):
            reasons.append('provenance boot binding differs')
        try:review=review_gpu(s,index,gles1=True)
        except (ValueError,TypeError,AttributeError,UnicodeError,RecursionError):review={'context':{},'rows':[],'issues':['invalid bounded envelope']}
        c=review['context'];egl=c.get('egl_lifecycle',{});java=s.get('javaEs1GpuLifecycle',{})
        if (not isinstance(s.get('gpuEs1Observations'),dict) or
            any('mirror differs' in x or 'invalid bounded' in x for x in review.get('issues',[])) or
            c.get('status')!='INVOKED' or not c.get('raw_sha256') or
            any(c.get(k) is not True for k in ('bundled','library_loaded','jni_invoked','invocation_attempted')) or c.get('error') or c.get('error_code')):
            reasons.append('ES1 raw envelope, invocation or mirror unverified')
        if (egl.get('status') not in ('OBSERVED','PARTIAL') or
            any(egl.get(k) is not True for k in ('previous_context_and_surfaces_restored','binding_readback_matches',
                'owned_cleanup_complete','query_attempted','dlopen_attempted','library_loaded',
                'glGetString_resolved','glGetError_resolved','dlclose_attempted','dlclose_succeeded',
                'symbol_image_query_attempted')) or
            type(egl.get('actual_gles_client_version')) is not int or egl['actual_gles_client_version']!=1 or
            type(egl.get('requested_gles_client_version')) is not int or egl['requested_gles_client_version']!=1 or
            egl.get('symbol_policy')!='DIRECT_DLSYM_LIBGLESV1_CM_NOT_LINKED_GLESV2' or
            egl.get('symbol_image_status')!='OBSERVED' or egl.get('symbol_image_path') not in
                ('/system/lib/libGLESv1_CM.so','/system/lib64/libGLESv1_CM.so') or
            egl.get('failure') is not None or egl.get('cleanup_errors')!=[] or egl.get('cleanup_errors_truncated') is not False):
            reasons.append('native ES1 context, source or cleanup unverified')
        if (not isinstance(java,dict) or java.get('status') not in ('OBSERVED','PARTIAL') or
            type(java.get('requested_gles_client_version')) is not int or java['requested_gles_client_version']!=1 or
            type(java.get('actual_gles_client_version')) is not int or java['actual_gles_client_version']!=1 or
            any(java.get(k) is not True for k in ('api_restore_call','binding_restore_call','binding_readback_matches',
                'owned_surface_destroy_call','owned_context_destroy_call')) or java.get('cleanup_error')):
            reasons.append('Java ES1 restoration or cleanup unverified')
        result['samples'].append({'index':index,'reasons':reasons,'raw_sha256':c.get('raw_sha256')})
        observations=s.get('observations',{});observations=observations if isinstance(observations,dict) else {}
        java_mirror=s.get('javaEs1GpuObservations',{});java_mirror=java_mirror if isinstance(java_mirror,dict) else {}
        cross_mirror=s.get('javaEs20InEs1GpuObservations',{})
        cross_mirror=cross_mirror if isinstance(cross_mirror,dict) else {}
        version=java_mirror.get('version',{});version=version.get('value') if isinstance(version,dict) else None
        for key,logical in requested.items():
            expected=_es1_expected_version(logical,version) if key=='version' else logical
            java_key='gpuEs1'+key.title()
            cross_key='gpuEs20InEs1'+key.title()
            entries=(('JAVA',observations.get(java_key),'android.opengl.GLES10.glGetString',java_mirror,java_key,'gpu.es1.'+key),
                ('JAVA',observations.get(cross_key),'android.opengl.GLES20.glGetString.in_ES1_context',cross_mirror,cross_key,'gpu.es20-in-es1.'+key),
                ('NATIVE_GPU',next((r['value'] for r in review['rows'] if r['key']=='gpu.gl.'+key),None),
                    'dlsym(libGLESv1_CM.so).glGetString.GL_'+key.upper(),None,None,'gpu.es1.'+key))
            for layer,e,source,mirror,flat_key,check_key in entries:
                valid=(not reasons and isinstance(expected,str) and 0<len(expected)<=4096 and
                    isinstance(e,dict) and e.get('status')=='OBSERVED' and e.get('source')==source and
                    e.get('layer')==layer and e.get('api_domain')=='GL' and e.get('truncated') is False and
                    type(e.get('api_error_code')) is int and e['api_error_code']==0 and
                    not e.get('error') and not e.get('error_code') and isinstance(e.get('value'),str) and 0<len(e['value'])<=4096)
                if valid and layer=='JAVA':valid=(e.get('query_attempted') is True and mirror.get(key)==e and s.get(flat_key)==e['value'])
                if valid and layer=='NATIVE_GPU':valid=e.get('api_domain')=='GL'
                result['checks'].append({'sample_index':index,'key':check_key,'layer':layer,'source':source,
                    'status':('match' if e['value']==expected else 'different') if valid else 'unverified',
                    'expected':expected,'observed':e.get('value') if valid else None})
    statuses=[x['status'] for x in result['checks']]
    result['status']='failed' if 'different' in statuses else 'pending' if 'unverified' in statuses else 'passed'
    return result


def gpu_quality(profile,samples,boot_id):
    """Compare sampled Java/direct GL strings; this grants no provider generation truth."""
    from .otistx_gpu_observations import review_gpu
    requested={k:profile.get('identity',{}).get('gpu.'+k) for k in ('vendor','renderer','version')
               if 'gpu.'+k in profile.get('identity',{})}
    result={'status':'not-requested','scope':'sampled Probe process Java GLES20 and JNI direct glGetString only',
        'generation_verification':'NOT_VERIFIED','all_apps_verification':'NOT_VERIFIED',
        'coverage':['JAVA GLES20 glGetString','JNI direct glGetString'],
        'lifecycle_scope':'Owned context/surface cleanup and binding restoration only; EGL error-state preservation and shared display lifetime not certified',
        'vulkan_scope':'Vulkan device name is compared separately in API checks; numeric capabilities/IDs remain physical and OEM authenticity is unverified',
        'checks':[],'samples':[]}
    if not requested:return result
    if not isinstance(samples,list) or len(samples)!=2:
        result.update(status='pending',reason='Exactly two Probe samples required');return result
    for index,sample in enumerate(samples):
        reasons=[];review={'context':{},'rows':[]}
        if not isinstance(sample,dict):reasons.append('invalid sample');sample={}
        boot=sample.get('bootId')
        if not isinstance(boot_id,str) or not boot_id.strip() or boot!=boot_id.strip() or sample.get('bootIdAfter')!=boot:
            reasons.append('missing or inconsistent caller/sample boot binding')
        provenance=sample.get('provenance')
        if 'provenance' in sample and (not isinstance(provenance,dict) or provenance.get('boot_id')!=boot):
            reasons.append('provenance boot binding differs or missing')
        try:review=review_gpu(sample,index)
        except (ValueError,TypeError,AttributeError,UnicodeError,RecursionError):
            reasons.append('invalid bounded GPU envelope')
        # Generation/profile-comparison issues from this observation parser remain
        # unverified, but do not invalidate a narrow comparison of measured strings.
        if any('mirror differs' in issue for issue in review.get('issues',[])):
            reasons.append('GPU raw JSON/mirror mismatch')
        context=review['context'];egl=context.get('egl_lifecycle',{})
        if (context.get('status')!='INVOKED' or any(context.get(k) is not True for k in
                ('bundled','library_loaded','jni_invoked')) or not context.get('raw_sha256')):
            reasons.append('GPU collector/raw evidence unavailable')
        if (egl.get('status') not in ('OBSERVED','PARTIAL') or
                any(egl.get(k) is not True for k in ('previous_context_and_surfaces_restored',
                    'binding_readback_matches','owned_cleanup_complete')) or
                egl.get('failure') is not None or egl.get('cleanup_errors')!=[] or
                egl.get('cleanup_errors_truncated') is not False or context.get('error') or context.get('error_code')):
            reasons.append('native GL lifecycle incomplete or error')
        lifecycle=sample.get('javaGpuLifecycle')
        if (not isinstance(lifecycle,dict) or lifecycle.get('status') not in ('OBSERVED','PARTIAL') or
                any(lifecycle.get(k) is not True for k in ('api_restore_call','binding_restore_call',
                    'binding_readback_matches','owned_surface_destroy_call','owned_context_destroy_call'))):
            reasons.append('Java GL restoration/owned cleanup unverified')
        result['samples'].append({'index':index,'status':'unverified' if reasons else 'bounded-observations',
            'reasons':reasons,'raw_sha256':context.get('raw_sha256'),'egl_status':egl.get('status'),
            'java_lifecycle_status':lifecycle.get('status') if isinstance(lifecycle,dict) else None,
            'vulkan_status':next((r['status'] for r in review['rows'] if r['key']=='gpu.vulkan'),'UNKNOWN')})
        observations=sample.get('observations',{})
        if not isinstance(observations,dict):observations={}
        for key,expected in requested.items():
            java_key='gpu'+key.title()
            entries=(('JAVA',observations.get(java_key),'android.opengl.GLES20.glGetString'),
                ('NATIVE_GPU',next((r['value'] for r in review['rows'] if r['key']=='gpu.gl.'+key),None),
                 'glGetString.GL_'+key.upper()))
            for layer,entry,source in entries:
                valid=(not reasons and isinstance(expected,str) and 0<len(expected)<=4096 and
                    isinstance(entry,dict) and entry.get('status')=='OBSERVED' and entry.get('layer')==layer and
                    entry.get('source')==source and entry.get('truncated',False) is False and
                    isinstance(entry.get('value'),str) and 0<len(entry['value'])<=4096 and
                    not entry.get('error') and not entry.get('error_code') and
                    ('api_error_code' not in entry or type(entry['api_error_code']) is int and entry['api_error_code']==0) and
                    (layer!='NATIVE_GPU' or entry.get('api_domain')=='GL' and
                     type(entry.get('api_error_code')) is int and entry['api_error_code']==0 and entry.get('truncated') is False))
                if valid and layer=='JAVA' and java_key in sample and sample[java_key]!=entry['value']:valid=False
                result['checks'].append({'sample_index':index,'key':'gpu.'+key,'source':source,'layer':layer,
                    'status':('match' if entry['value']==expected else 'different') if valid else 'unverified',
                    'expected':expected,'observed':entry.get('value') if valid else None})
    statuses=[r['status'] for r in result['checks']]
    result['status']='failed' if 'different' in statuses else 'pending' if 'unverified' in statuses else 'passed'
    if any(isinstance(s,dict) and ('gpuEs1Collector' in s or 'javaEs1GpuObservations' in s) for s in samples):
        result['gles1']=gpu_es1_quality(profile,samples,boot_id)
        result['coverage']+=['JAVA GLES10 glGetString','JNI direct GLES1 glGetString']
        if any(isinstance(s,dict) and 'javaEs20InEs1GpuObservations' in s for s in samples):
            result['coverage'].append('JAVA GLES20 glGetString in owned ES1 context')
        result['scope']+='; separately checked ES1 context/derived driver label'
        if result['gles1']['status']=='failed':result['status']='failed'
        elif result['gles1']['status']=='pending' and result['status']!='failed':result['status']='pending'
    else:result['gles1']={'status':'not-measured','scope':'ES1 not provided by this Probe; no ES1 coverage claim'}
    return result


def assess(profile,*,properties=None,probe=None,native=None,before_native=None,transition=None,
           restore=None,reboot=None,manual=None,profile_sha256=None):
    props=properties or {};probe=probe or {};native=native or {};checks=probe.get('checks',[])
    rows={}
    rows['reference']=reference_review(profile)
    rows['transition']={'status':'passed' if transition and transition.get('readback_verified') is True and
        transition.get('manifest_written') is True else 'pending',
        'detail':transition or 'Chưa có receipt readback cho lần chuyển này',
        'scope':'managed overrides only; first baseline is observed, not factory certified'}
    if props.get('different'):
        rows['transition'].update(status='failed',property_mismatches=props['different'])
    contract=feature_contract(profile)
    rows['toggles']={'status':'passed' if transition and transition.get('feature_contract_verified') is True else 'pending',
                     'contract':contract,'scope':'configuration/readback; runtime effects measured separately'}
    rows['surfaces']=_measured(checks,('build.','cpu.','kernel.','identity.'),required=True)
    if not native.get('readings',{}).get('kernel') or not native.get('readings',{}).get('cpuinfo'):
        rows['surfaces']['status']='pending' if rows['surfaces']['status']!='failed' else 'failed'
    rows['surfaces']['native_scope']=native.get('scope','not-measured')
    rows['surfaces']['third_party_native_attestation']='not-certified'
    from .rom_compatibility import BASE_HASHES
    from .probe import valid_reuse_evidence
    probe_valid=(probe.get('status')=='complete' and len(probe.get('samples',[]))==2 and
                 (probe.get('cleanup')=='removed' or probe.get('cleanup')=='preserved' and valid_reuse_evidence(probe)) and not probe.get('error') and
                 set(BASE_HASHES).issubset(probe.get('components',{})))
    component_bad=any(item.get('status')!='match' for item in probe.get('components',{}).values())
    if not probe_valid or component_bad:
        rows['surfaces']['status']='failed' if component_bad else 'pending'
    region=_measured(checks,('operator.','gps.','region.','legacy.values.CountryCode'),
        required=bool(profile.get('identity',{}).get('operator.numeric') or profile.get('workflow') or profile.get('extended',{}).get('gps.enabled')=='true'))
    if props.get('status')=='different' and any(c['key']=='persist.sys.timezone' for c in props.get('different',[])):region['status']='failed'
    if profile.get('extended',{}).get('gps.enabled')=='true':
        region['gps_scope']='Controlled getter plus fresh GPS-provider API reading; satellite/hardware authenticity not certified'
        if not any(c.get('key')=='region.gpsFix' and c.get('status')=='match' for c in checks) and region['status']=='passed':region['status']='pending'
    rows['region']=region
    rows['hardware_views']=_measured(checks,('memory.','display.','gpu.'),required=any(
        profile.get('extended',{}).get(k+'.enabled')=='true' for k in ('memory','display')) or any('gpu.'+k in profile.get('identity',{}) for k in ('vendor','renderer','version')))
    rows['hardware_views']['meaning']='API view versus native shell baseline; physical hardware is not changed'
    requested_ext=profile.get('extended',{})
    readings=native.get('readings',{})
    needed_native=[]
    if requested_ext.get('memory.enabled')=='true' and not readings.get('meminfo'):needed_native.append('meminfo')
    if requested_ext.get('display.enabled')=='true' and not (readings.get('display_size') and readings.get('display_density')):needed_native.append('display')
    gpu=gpu_quality(profile,probe.get('samples'),readings.get('boot_id'))
    rows['hardware_views']['gpu_evidence']=gpu
    if gpu['status']=='failed':rows['hardware_views']['status']='failed'
    elif gpu['status']=='pending':
        needed_native.append('gpu-direct-gl')
        if rows['hardware_views']['status']=='passed':rows['hardware_views']['status']='pending'
    if needed_native and rows['hardware_views']['status']=='passed':rows['hardware_views']['status']='pending'
    rows['hardware_views']['missing_native_views']=needed_native
    if not probe_valid:
        for key in ('region','hardware_views'):
            if rows[key]['status']=='passed':rows[key]['status']='pending'
    # These checks remain part of acceptance even when their labels do not fit
    # one of the three user-facing API groups (legacy identifiers, timestamps,
    # step sensors, parser/matcher effects). Never drop an unsupported request.
    if any(c.get('status')=='different' for c in checks):rows['surfaces']['status']='failed'
    elif any(c.get('status')!='match' for c in checks) and rows['surfaces']['status']=='passed':rows['surfaces']['status']='pending'
    required_api={'build.'+key for key in profile.get('build',{})}
    ext=profile.get('extended',{});identity=profile.get('identity',{})
    for group,keys in {'cpu':('cpu.runtimeAvailableProcessors','cpu.identities','cpu.maxFrequenciesKHz'),
        'memory':('memory.totalBytes',),'display':('display.size','display.dpi'),
        'gps':('gps.latitude','gps.longitude'),'kernel':('kernel.release','kernel.uptimeBaseMillis'),
        'step':('step.base','step.perSecond'),'install':('install.firstMillis','install.updateMillis')}.items():
        if ext.get(group+'.enabled')=='true':required_api.update(keys)
    required_api.update(key for key in ('gpu.vendor','gpu.renderer','gpu.version','operator.numeric','operator.name') if key in identity)
    if 'gpu.renderer' in identity:required_api.add('gpu.vulkan.deviceName')
    required_api.update('region.'+key for key in ('locale','timezone') if key in profile.get('workflow',{}))
    omitted=sorted(required_api-{c.get('key') for c in checks})
    if omitted and rows['surfaces']['status']=='passed':rows['surfaces']['status']='pending'
    rows['surfaces']['missing_requested_checks']=omitted
    # Ordinary Info Restore cannot attest recovery from a failed operation or Safe Mode.
    rows['recovery']={'status':'pending','normal_restore_verified':bool(restore and restore.get('all_targets_readback_verified') is True and
        restore.get('boot_verified') is True and restore.get('profile_sha256')==profile_sha256),
        'detail':restore or 'Snapshot integrity is not a live restore test'}
    rows['reboot']={'status':'passed' if reboot and reboot.get('boot_id_changed') is True and
        reboot.get('same_profile_generation') is True and reboot.get('second_probe_matches') is True else 'pending',
        'detail':reboot or 'Chưa đo lại qua lần reboot tiếp theo'}
    manual=manual if isinstance(manual,dict) else {}
    required_manual=('touch','wifi','sim','sound')
    manual_bound=bool(profile_sha256 and native.get('readings',{}).get('boot_id') and manual.get('profile_sha256')==profile_sha256 and
        manual.get('boot_id')==native.get('readings',{}).get('boot_id'))
    readings=native.get('readings',{})
    healthy=readings.get('boot_complete')=='1' and bool(readings.get('system_server'))
    rows['stability']={'status':'failed' if manual_bound and any(manual.get(k)=='failed' for k in required_manual) else
        'passed' if healthy and manual_bound and all(manual.get(k)=='passed' for k in required_manual) else 'pending',
        'scope':'boot/process sample plus explicitly bound user observations',
        'manual':manual if manual_bound else None,'automatic_boot_sample':healthy}
    rows['completion']={'status':'passed','policy':'Only all ten passed means accepted; applied is a write milestone'}
    for key,title in CRITERIA:rows[key]['title']=title
    failed=[key for key,row in rows.items() if row['status']=='failed']
    pending=[key for key,row in rows.items() if row['status']=='pending']
    return {'schema':1,'profile_sha256':profile_sha256,'status':'failed' if failed else 'pending' if pending else 'accepted',
        'criteria':rows,'failed':failed,'pending':pending,'properties':props,'probe_status':probe.get('status'),
        'native':native,'before_native':before_native,
        'application_samples':probe.get('samples',[]),
        'scope':'profile/runtime QA, not OEM authenticity or detection-evasion certification'}


def save(folder,report):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    write_json(folder/'acceptance.json',report)
    template={'profile_sha256':report.get('profile_sha256'),
        'boot_id':report.get('native',{}).get('readings',{}).get('boot_id'),
        'touch':'pending','wifi':'pending','sim':'pending','sound':'pending'}
    write_json(folder/'manual-template.json',template)
    labels={'passed':'Đạt trong phạm vi đã đo','failed':'Chưa đạt','pending':'Thiếu bằng chứng'}
    rows=''.join('<tr><td>'+html.escape(row['title'])+'</td><td>'+labels[row['status']]+'</td><td><pre>'+
        html.escape(json.dumps({k:v for k,v in row.items() if k not in ('title','checks')},ensure_ascii=False,indent=2))+'</pre></td></tr>'
        for row in report['criteria'].values())
    page='<!doctype html><meta charset="utf-8"><title>Nghiệm thu HChanger</title><style>body{font:15px Segoe UI;margin:28px}td,th{padding:10px;border:1px solid #ddd;text-align:left;vertical-align:top}table{border-collapse:collapse;width:100%}pre{white-space:pre-wrap}</style>'
    page+='<h1>Nghiệm thu 10 tiêu chí</h1><p>Trạng thái: '+html.escape(report['status'])+'</p><p>Ghi profile xong không đồng nghĩa đã nghiệm thu. Xem phạm vi bằng chứng ở từng mục.</p><table><tr><th>Tiêu chí</th><th>Kết quả</th><th>Phạm vi / còn thiếu</th></tr>'+rows+'</table><p><a href="acceptance.json">Bằng chứng JSON</a></p>'
    for relative,label in (('app/report.html','Phép đo ứng dụng trước reboot kiểm chứng'),('app-after-reboot/report.html','Phép đo ứng dụng sau reboot kiểm chứng')):
        if (folder/relative).is_file():page+='<p><a href="'+relative+'">'+label+'</a></p>'
    page+='<p>Kiểm tra cảm ứng, kết nối Wi-Fi, SIM và âm thanh bằng thao tác thực tế. <a href="manual-template.json">Mẫu ghi quan sát thủ công</a>: chỉ đổi từng mục thành passed hoặc failed sau khi đã thử. Bằng chứng ràng buộc hồ sơ và lần boot, không phải phép đo tự động.</p>'
    native=report.get('native',{}).get('readings',{});sample=(report.get('application_samples') or [{}])[-1]
    comparisons=(('Kernel',native.get('kernel'),sample.get('kernelRelease')),
        ('CPU',native.get('cpuinfo'),sample.get('cpuinfo')),
        ('RAM',native.get('meminfo'),sample.get('memoryTotal')),
        ('Màn hình',native.get('display_size'),str(sample.get('width'))+' × '+str(sample.get('height'))),
        ('GPU (ADB shell)',native.get('gpu','Chưa có phép đo SurfaceFlinger qua shell; xem GPU JNI ở bảng tiêu chí'),sample.get('gpuRenderer')))
    page+='<h2>Đường đọc native shell và ứng dụng</h2><p>Hai đường đọc có thể khác nhau khi mô phỏng API; không suy ra phần cứng vật lý đã thay đổi.</p><table><tr><th>Mục</th><th>ADB native shell</th><th>Ứng dụng</th></tr>'
    for label,left,right in comparisons:page+='<tr><td>'+label+'</td><td><pre>'+html.escape(str(left)[:10000])+'</pre></td><td><pre>'+html.escape(str(right)[:10000])+'</pre></td></tr>'
    page+='</table>'
    (folder/'acceptance.html').write_text(page,encoding='utf-8')
    return folder/'acceptance.html'


def restore_evidence(directory,serial,digest):
    from .storage import Store
    directory=Path(directory)
    for path in sorted(directory.glob('*.restore-state.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True):
        try:
            data=json.loads(path.read_text(encoding='utf-8'))
            if not (data.get('serial')==serial and data.get('profile_sha256')==digest and
                    data.get('all_targets_readback_verified') is True and data.get('boot_verified') is True):continue
            folder=path.with_name(path.name.removesuffix('.restore-state.json'))
            record=Store(directory.parent).load(folder,serial,'profile')
            observed=hashlib.sha256(json.dumps({'targets':record['targets'],'files':record['files']},sort_keys=True).encode()).hexdigest()
            from .restore_binding import identify
            payloads={row['target']:(folder/row['target']).read_bytes() for row in record['targets'] if row['exists']}
            binding=identify(directory.parent,serial,payloads)
            if data.get('backup_content_sha256')==observed and binding and binding['profile_sha256']==digest:
                return {**data,'receipt':str(path)}
        except (OSError,ValueError,KeyError,TypeError):continue
    return None


def validation_target(root,serial,transaction=None,*,active_sha256=None):
    from .change_plan import freeze_profile
    root=Path(root).resolve()
    if active_sha256 is not None and not re.fullmatch('[0-9a-f]{64}',active_sha256):raise ValueError('Chưa xác minh đúng thế hệ profile đang chạy: không đọc được hash cấu hình')
    paths=[Path(transaction).resolve()] if transaction else sorted((root/serial/'Transactions').glob('*.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    for path in paths:
        if not path.is_relative_to(root) or path.parent.name!='Transactions' or path.is_symlink() or path.stat().st_size>8*1024**2:raise ValueError('Transaction đối chiếu ngoài thư mục backup hoặc quá lớn')
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('stage') not in ('applied','applied-with-warnings'):continue
        allowed=data.get('transport_binding',{}).get('allowed',[])
        if serial!=data.get('serial') and serial not in allowed:raise ValueError('Transaction không thuộc máy đang chọn')
        plan=data.get('plan',{});profile,digest=freeze_profile(plan['profile'])
        if digest!=plan.get('profile_sha256'):raise ValueError('Profile trong transaction không khớp SHA-256')
        if active_sha256 is not None:
            from .runtime_patch import payloads,ACTIVE
            expected=hashlib.sha256(payloads(profile)[ACTIVE]).hexdigest()
            if active_sha256!=expected:
                if transaction:raise ValueError('Máy không còn chạy đúng thế hệ profile của transaction; không gán kết quả cho hồ sơ cũ')
                continue
        return path,data,profile,digest
    if active_sha256 is not None:raise ValueError('Chưa có transaction đúng thế hệ profile đang chạy; chưa đối chiếu với hồ sơ cũ')
    raise ValueError('Chưa có Change đã ghi/boot thành công để nghiệm thu; chọn đúng transaction')


def run_existing(adb,serial,apk,root,output,*,transaction=None,reboot=False,manual=None):
    from .profile_audit import collect
    from .probe import verify
    from .change_plan import verification_summary
    from .runtime_patch import payloads,ACTIVE
    current=adb.shell(serial,'sha256sum /system/'+ACTIVE,check=False).split()
    path,record,profile,digest=validation_target(root,serial,transaction,active_sha256=current[0] if current else '')
    output=Path(output)
    before=collect_native(adb,serial)
    # Prevent accidentally measuring another profile under an old task label.
    expected=hashlib.sha256(payloads(profile)[ACTIVE]).hexdigest()
    current=adb.shell(serial,'sha256sum /system/'+ACTIVE,check=False).split()
    if not current or current[0]!=expected:raise ValueError('Máy không còn chạy đúng thế hệ profile của transaction; không gán kết quả cho hồ sơ cũ')
    first=verify(adb,serial,apk,output/'app',profile)
    app=json.loads((first/'report.json').read_text(encoding='utf-8'))
    native=collect_native(adb,serial);reboot_receipt=None
    if reboot:
        initial=native.get('readings',{}).get('boot_id')
        adb.android(serial,reboot=True)
        second=verify(adb,serial,apk,output/'app-after-reboot',profile)
        app=json.loads((second/'report.json').read_text(encoding='utf-8'))
        native=collect_native(adb,serial)
        current=adb.shell(serial,'sha256sum /system/'+ACTIVE,check=False).split()
        reboot_receipt={'boot_id_changed':bool(initial and native.get('readings',{}).get('boot_id') and initial!=native['readings']['boot_id']),
            'same_profile_generation':bool(current and current[0]==expected),
            'second_probe_matches':verification_summary(app)['status']=='verified'}
    props=collect(adb,serial,profile)
    snapshot=Path(record['snapshot']).resolve()
    if not snapshot.is_relative_to(Path(root).resolve()):raise ValueError('Snapshot nằm ngoài thư mục backup hiện tại')
    state_path=snapshot.with_name(snapshot.name+'.change-state.json')
    state=json.loads(state_path.read_text(encoding='utf-8'))
    if state.get('profile_sha256')!=digest:raise ValueError('Snapshot/checkpoint không thuộc đúng profile đang nghiệm thu')
    restore=restore_evidence(path.parent.parent,record['serial'],digest)
    report=assess(profile,properties=props,probe=app,native=native,before_native=before,
        transition=state,restore=restore,reboot=reboot_receipt,manual=manual,profile_sha256=digest)
    report.update(transaction=str(path),serial=serial)
    report_path=save(output,report)
    return {'status':report['status'],'report':str(report_path),'failed':report['failed'],'pending':report['pending']}
