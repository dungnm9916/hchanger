"""Keep utility windows on the same available screen as their owner."""


def bounded_position(x,y,width,height,left,top,screen_width,screen_height):
    return (max(left,min(x,left+max(0,screen_width-width))),
            max(top,min(y,top+max(0,screen_height-height))))


def fit_window(window,*,owner=None,center=False):
    screen=(owner.screen() if owner is not None else window.screen())
    if screen is None:return
    available=screen.availableGeometry()
    window.resize(max(window.minimumWidth(),min(window.width(),max(1,available.width()-32))),
                  max(window.minimumHeight(),min(window.height(),max(1,available.height()-40))))
    frame=window.frameGeometry()
    x,y=frame.x(),frame.y()
    if center:
        anchor=owner.frameGeometry() if owner is not None else available
        x=anchor.center().x()-frame.width()//2;y=anchor.center().y()-frame.height()//2
    x,y=bounded_position(x,y,frame.width(),frame.height(),available.x(),available.y(),available.width(),available.height())
    window.move(x,y)
