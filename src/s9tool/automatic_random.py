"""AutomaticProfiles/Profiles formulas, respecting explicitly disabled groups."""
import math


def apply(ext,rng,now):
    def enabled(group):return ext.get(group+'.enabled')=='true'
    def between(low,high):return low if low==high else low+(high-low)*rng.random()
    base=int(ext.get('step.base','1000'));speed=float(ext.get('step.perSecond','1.2'))
    steps=rng.randint(0 if base==0 else base//4,min(10000000,max(base+1,base*4)))
    pace=between(speed/2,min(10,speed*1.5))
    if enabled('step'):
        ext.update({'step.base':str(steps),'step.perSecond':str(pace)})
    if enabled('install'):
        low=int(ext.get('install.minDays','7'));high=int(ext.get('install.maxDays','30'))
        age=rng.randint(low*86400000,high*86400000);first=now-age
        if first<0:raise ValueError('Ngày cài ngẫu nhiên trước Unix epoch')
        ext.update({'install.firstMillis':str(first),'install.updateMillis':str(rng.randint(first,now))})
    if enabled('gps'):
        latitude=math.radians(float(ext['gps.latitude']));longitude=math.radians(float(ext['gps.longitude']))
        distance=100*math.sqrt(rng.random())/6371000;angle=between(0,2*math.pi)
        target=math.asin(math.sin(latitude)*math.cos(distance)+math.cos(latitude)*math.sin(distance)*math.cos(angle))
        lon=longitude+math.atan2(math.sin(angle)*math.sin(distance)*math.cos(latitude),math.cos(distance)-math.sin(latitude)*math.sin(target))
        altitude=float(ext.get('gps.altitude','10'))
        ext.update({'gps.latitude':str(math.degrees(target)),'gps.longitude':str((math.degrees(lon)+540)%360-180),
            'gps.altitude':str(between(max(-12000,altitude-10),min(100000,altitude+10))),
            'gps.speed':str(pace*between(.55,.8) if enabled('step') else between(.2,2)),
            'gps.bearing':str(between(0,359.999999)),'gps.accuracy':str(between(3,20)),
            'gps.verticalAccuracy':str(between(5,30)),'gps.speedAccuracy':str(between(.05,.5)),
            'gps.bearingAccuracy':str(between(1,10))})
    if enabled('kernel'):
        hours=int(ext.get('kernel.uptimeBaseMillis','86400000'))/3600000
        ext['kernel.uptimeBaseMillis']=str(int(between(max(1/3600,hours/4),max(1/3600,min(8760,hours*3)))*3600000))
    if enabled('battery'):
        design=int(ext.get('battery.designCapacityMah','3500'))
        cycle=int(ext.get('battery.cycleCount','100'))
        # Drift cycle count ±20% each randomize, bounded to plausible wear range.
        # Cycle count 50–400: realistic wear range per hướng dẫn PHẦN 5 C9.
        new_cycle=max(50,min(400,cycle+rng.randint(-cycle//5-1,max(1,cycle//5))))
        # Temperature 28–36 °C expressed as tenths (280–360).
        temp=int(ext.get('battery.temperatureTenths','300'))
        new_temp=max(280,min(360,temp+rng.randint(-15,15)))
        ext.update({
            'battery.designCapacityMah':str(design),
            'battery.cycleCount':str(new_cycle),
            'battery.temperatureTenths':str(new_temp),
            'battery.voltageMv':str(rng.randint(3700,4350)),
        })
    return ext
