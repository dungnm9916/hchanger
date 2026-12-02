"""Persist reference UI choices only; never persist a randomized identity preview."""
import json
from .app_preferences import load_preferences,_save_preferences

FLAGS=('random_brand','random_model_choice','random_country','random_sim','always_view','google_toggle','auto_install')
CHOICES=('brand_combo','catalog','country_combo','sim_combo')


def save(window):
    flags={key:getattr(window,key).isChecked() for key in FLAGS}
    choices={key:getattr(window,key).currentText() for key in CHOICES}
    choices['clear_mode']=window.clear_option.currentData()
    _save_preferences(window.root,{'ui_options':{'flags':flags,'choices':choices}})


def restore(window):
    config=load_preferences(window.root).get('ui_options',{})
    if not isinstance(config,dict):return
    choices=config.get('choices',{});flags=config.get('flags',{})
    if not isinstance(choices,dict) or not isinstance(flags,dict):return
    for key in CHOICES:
        value=choices.get(key)
        if not isinstance(value,str) or len(value)>512:continue
        field=getattr(window,key);index=field.findText(value)
        if index>=0:field.setCurrentIndex(index)
    # Clear selection is reconstructed without triggering a modal at startup.
    mode=choices.get('clear_mode','none')
    if mode not in ('none','apps','gmail-apps','format-data'):mode='none'
    data=json.loads(window.editor.toPlainText());cleanup={'mode':mode}
    packages=window.packages.toPlainText().splitlines()
    if mode=='apps' and not packages:mode='none';cleanup={'mode':'none'}
    elif mode in ('apps','gmail-apps'):cleanup['packages']=packages
    if mode=='gmail-apps':
        from .app_preferences import uninstall_selection
        cleanup['uninstall']=uninstall_selection(window.root)
    from .cleanup import validate_cleanup
    validate_cleanup(cleanup);data['cleanup']=cleanup
    window.clear_option.blockSignals(True);window.clear_option.setCurrentIndex(window.clear_option.findData(mode));window.clear_option.blockSignals(False)
    window.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
    for key in FLAGS:
        value=flags.get(key)
        if type(value) is not bool:continue
        field=getattr(window,key)
        if key=='auto_install':
            if value:
                from .install_catalog import folder_plan
                folder=load_preferences(window.root).get('apk_folder')
                if folder:
                    data=json.loads(window.editor.toPlainText());data.setdefault('workflow',{})['install_apks']=folder_plan(folder)
                    window.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
            continue
        field.setChecked(value)
