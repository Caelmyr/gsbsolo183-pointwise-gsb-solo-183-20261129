"""Procedural receipt charts with native illuminated indicator groups."""
from datetime import datetime,timedelta,timezone

import numpy as np
from PIL import Image,ImageDraw

from .frame import Frame,Scene

WIDTH,HEIGHT=466,288
TRAINING_SOURCE="shimfolio-count-receipts-h3-v1"
TRAINING_LABEL="H-3 · Shim projection receipts"


def chip_chart(index):
    y,x=np.indices((HEIGHT,WIDTH))
    base=np.full((HEIGHT,WIDTH,3),[62,68,63],dtype=float)
    sheet=(x>=38)&(x<=428)&(y>=39)&(y<=246)
    shadow=3*np.sin(x/19)+2*np.cos((x+y)/23)+2.5*np.cos(y/17)
    base[sheet]=[201,203,190]
    base[sheet]+=shadow[sheet,None]
    for left,right,top,bottom in ((107,149,65,161),(276,311,160,204)):
        footprint=(x>=left)&(x<=right)&(y>=top)&(y<=bottom)
        base[footprint]=[105,112,105]
    for row in (74,90,105,121,136,152):
        gate=(x>=115)&(x<=124)&(abs(y-row)<=3)
        base[gate]=[67,73,68]
        if index==0:
            lit=(x>=117)&(x<=121)&(abs(y-row)<=1)
            base[lit]=[237,245,226]
    for row,n in ((167,0 if index==1 else 1),(191,2 if index==1 else 3)):
        band=(x>=282)&(x<=296)&(abs(y-row)<=2)
        base[band]=[56,61,55]
        if n:
            base[(x>=285)&(x<285+n)&(y==row)]=[239,240,224]
    ink=(x-79)**2+(y-194)**2<77
    base[ink]=[63,67,70]
    for m,c in ((74,[50,101,155]),(372,[171,95,73]),(402,[105,141,121])):
        base[(abs(x-m)<7)&(y>=52)&(y<=61)]=c
    im=Image.fromarray(np.rint(base.clip(0,255)).astype(np.uint8))
    label=ImageDraw.Draw(im)
    label.text((92,49),"H-3 / ORTHOGRAPHIC RECEIPTS",fill=(59,69,60))
    label.text((267,216),"TOP TIER",fill=(59,69,60))
    return np.asarray(im)


def survey_frames():
    at=datetime(2026,11,28,9,0,tzinfo=timezone.utc)
    types=("H-3 · Orthographic chart","H-3 · Flat probe chart","H-3 · High probe chart","H-3 · Panel reference")
    output=[]
    for index,name in enumerate(types):
        valid=np.ones((HEIGHT,WIDTH),dtype=bool)
        if index in (1,2):
            valid[226:230,73+index*14:85+index*14]=False
        settings=Scene.read({"name":name,"captured_at":(at+timedelta(minutes=index*5)).isoformat(),
            "orientation":"upright","light_mode":"reflected","instrument":"H-3 optical indicator chart",
            "specimen_kind":"projection-reference" if index==0 else "top-tier-proof" if index<3 else "receipt-substrate",
            "specimen_part":"receipt-strip","mm_per_pixel":.025,
            "notes":"Procedural indicator receipt. The marks directly encode measured integer tick counts."},synthetic=True)
        output.append(Frame(chip_chart(index),valid,settings))
    return output
