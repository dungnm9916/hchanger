"""Independent comparisons over both saved collector app samples."""
import json,re,math
from pathlib import Path
from collections import Counter
from s9tool.storage import write_json


def compare(profile, app):
    checks=[]; ext=profile['extended']
    def check(key,expected,observed,tolerance=None):
        if observed is None or (isinstance(observed,str) and observed.startswith('ERROR')) or (isinstance(observed,list) and any(v is None or (isinstance(v,str) and v.startswith('ERROR')) for v in observed)):status='unverified'
        else:
            try:ok=abs(float(expected)-float(observed))<=tolerance if tolerance is not None else expected==observed
            except (ValueError,TypeError):ok=False
            status='match' if ok else 'different'
        checks.append({'key':key,'expected':expected,'observed':observed,'status':status})
    for key,value in profile.get('build',{}).items():check('build.'+key,value,app.get('build',{}).get(key.upper()))
    for key,field in [('gpu.vendor','GLES20_vendor'),('gpu.renderer','GLES20_renderer'),('gpu.version','GLES20_version')]:
        if key in profile.get('identity',{}):check(key,profile['identity'][key],app.get('gpu',{}).get(field))
    if ext.get('memory.enabled')=='true':check('memory.totalBytes',int(ext['memory.totalBytes']),app.get('memory',{}).get('totalBytes'))
    if ext.get('display.enabled')=='true':
        display=app.get('display',{});check('display.dpi',int(ext['display.dpi']),display.get('densityDpi'))
        size=[display.get('realWidth'),display.get('realHeight')]
        check('display.size',sorted([int(ext['display.width']),int(ext['display.height'])]),sorted(size) if None not in size else None)
    if ext.get('kernel.enabled')=='true':check('kernel.unameRelease',ext['kernel.release'],app.get('runtime',{}).get('uname',{}).get('release'))
    if ext.get('gps.enabled')=='true':
        for field in ['latitude','longitude','altitude','speed','bearing','accuracy','verticalAccuracy','speedAccuracy','bearingAccuracy']:
            if 'gps.'+field in ext:check('gps.'+field,ext['gps.'+field],app.get('syntheticLocation',{}).get('getters',{}).get(field),0.0001)
    if ext.get('cpu.enabled')=='true':
        cpu=app.get('cpu',{});count=int(ext['cpu.coreCount']);target='0' if count==1 else '0-'+str(count-1)
        for field in ['possible','present']:check('cpu.'+field,target,str(cpu[field]).strip() if field in cpu else None)
        check('cpu.runtimeAvailableProcessors',count,cpu.get('runtimeAvailableProcessors'))
        if ext.get('cpu.frequencyAvailable')=='true':
            observed=cpu.get('maxFrequenciesKHz');check('cpu.maxFrequenciesKHz',ext['cpu.maxFrequenciesKHz'].split(','),[str(v).strip() for v in observed] if isinstance(observed,list) else None)
        if ext.get('cpu.procAvailable')=='true':
            raw=app.get('hardware',{}).get('cpuInfo','');ids=[]
            for block in re.split(r'\n\s*\n',raw):
                fields={k.strip().lower():v.strip() for k,v in re.findall(r'^([^:\n]+):\s*(.*)$',block,re.M)}
                if 'processor' not in fields:continue
                try:ids.append(f"{int(fields['cpu implementer'],0):02x}:{int(fields['cpu part'],0):03x}:{int(fields['cpu variant'],0)}:{int(fields['cpu revision'],0)}")
                except (KeyError,ValueError):ids=[];break
            check('cpu.coreIdentities',ext['cpu.identities'].lower(),','.join(ids).lower() if ids else None)
    if ext.get('install.enabled')=='true' and ext.get('install.perPackage')!='true':
        packages=app.get('packages',{})
        if isinstance(packages,dict):
            for package,values in packages.items():
                if not isinstance(values,dict):continue
                for prop,field in [('install.firstMillis','firstInstallTime'),('install.updateMillis','lastUpdateTime')]:
                    if prop in ext:check(prop+'.'+package,int(ext[prop]),values.get(field))
    check('uid.ProcessVsOs',app.get('uid'),app.get('runtime',{}).get('osGetuid'))
    return checks


def audit_case(case):
    folder=Path(case['collector']);profile=json.loads(Path(case['profile']).read_text(encoding='utf-8'));samples=[]
    for i in [1,2]:
        sample=json.loads((folder/f'app-{i}.json').read_text(encoding='utf-8-sig'))
        checks=compare(profile,sample);samples.append({'sample':i,'counts':dict(Counter(c['status'] for c in checks)),'checks':checks})
    result={'model':case['model'],'samples':samples,'scope':'API comparisons of both saved collector samples; no native/attestation acceptance'}
    out=Path(case['profile']).parent/'TWO-SAMPLE-CHECKS.json';write_json(out,result)
    return result

if __name__=='__main__':
    run=Path(Path('s9tool/build/current-deep-session.txt').read_text(encoding='utf-8'));summary=json.loads((run/'SUMMARY.json').read_text(encoding='utf-8'))
    for case in summary['cases']:
        if case.get('collector'):print(case['number'],[s['counts'] for s in audit_case(case)['samples']])
