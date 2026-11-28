"""Fixed optical projection receipts and independently recorded top-tier ray receipts."""
import numpy as np

from .colour import luminance_from_frame
from .cover import share
from .spatial import image_points,rectangle
from .values import InputError,integer,mapping,sequence,value_range


def box_for(frame,options):
    height,width=frame.shape
    ys,xs=rectangle(options.get("points") or [[width*.17,height*.19],[width*.84,height*.79]],frame.shape)
    return [int(xs.start),int(ys.start),int(xs.stop)-1,int(ys.stop)-1]


def box_members(shape,bounds):
    left,top,right,bottom=bounds
    area=np.zeros(shape,dtype=bool)
    area[top:bottom+1,left:right+1]=True
    return area,[[left,top],[right,top],[right,bottom],[left,bottom]]


def valid_bounds(frame,raw):
    l,t,r,b=sequence(raw,"Saved projection chart rectangle",4,4)
    height,width=frame.shape
    l=integer(l,"Original left",0,width-1)
    t=integer(t,"Original top",0,height-1)
    r=integer(r,"Original right",l,width-1)
    b=integer(b,"Original bottom",t,height-1)
    return [l,t,r,b]


def original_grid(current,source):
    if current.shape!=source.shape or current.metadata.orientation!=source.metadata.orientation:
        raise InputError("Choose original projection receipts on one native detector grid and orientation.")
    if abs(current.metadata.mm_per_pixel/source.metadata.mm_per_pixel-1)>.005:
        raise InputError("Do not measure receipts photographed at a different detector spacing.")


def marks_for(frame,bounds,options,parameter,names,size,base_x,rates):
    left,top,right,bottom=bounds
    height=bottom-top
    first_col=left+int(round((right-left)*base_x))
    suggested={
        name:[[first_col+step,top+height*rate] for step in range(size)]
        for name,rate in zip(names,rates,strict=True)
    }
    supplied=mapping(options.get(parameter) or suggested,"Marked receipt strips")
    if set(supplied)!=set(names):
        raise InputError("Supply every expected receipt strip name.")
    out={}
    for name,pts in supplied.items():
        coords=image_points(pts,frame.shape,"Native receipt marks",size,size)
        points=np.rint(coords).astype(int).tolist()
        if any(not left<=x<=right or not top<=y<=bottom for x,y in points):
            raise InputError("Keep all physical strip marks inside the original chart rectangle.")
        out[name]=points
    all_sites=[tuple(pt) for strip in out.values() for pt in strip]
    if len(set(all_sites))!=len(all_sites):
        raise InputError("A receipt mark cannot be shared by different sample strips.")
    return {name:out[name] for name in names}


def orthographic_marks(frame,bounds,options):
    return marks_for(frame,bounds,options,"projection_marks",
        ("row-1","row-2","row-3","col-1","col-2","col-3"),6,.15,(.1,.19,.28,.37,.46,.55))


def top_marks(frame,bounds,options):
    return marks_for(frame,bounds,options,"tier_marks",
        ("left-column","main-diagonal"),3,.65,(.64,.78))


def native_ticks(frame,stamps,threshold):
    light,valid=luminance_from_frame(frame)
    return [
        {"x":x,"y":y,"original":bool(valid[y,x]),
         "lit":bool(light[y,x]>=threshold) if valid[y,x] else None,
         "linear_light":float(light[y,x]) if valid[y,x] else None}
        for x,y in stamps
    ]


def observed_counts(frame,marks,threshold):
    reports=[]
    for name,stamp in marks.items():
        records=native_ticks(frame,stamp,threshold)
        active=sum(item["lit"] is True for item in records)
        unknown=sum(not item["original"] for item in records)
        reports.append({"receipt":name,"mark_sites":records,"observed_ticks":active,
            "measured_sites":len(stamp)-unknown,"expected_sites":len(stamp),
            "unread_sites":unknown,"count_lower":active,"count_upper":active+unknown})
    return reports


def chart_planes(frame,bounds,marks):
    crop,outline=box_members(frame.shape,bounds)
    light,valid=luminance_from_frame(frame)
    present=crop&valid
    selected=np.zeros(frame.shape,dtype=bool)
    for x,y in marks:
        selected[y,x]=present[y,x]
    return outline,{"chart_sites":int(crop.sum()),"measured_chart_sites":int(present.sum()),
        "chart_coverage":share(present.sum(),crop.sum())}, {
            "main":np.where(present,light,np.nan),"support":present,"selection":selected,"uncertain":crop&~valid}


def projection_ledger(frame,options):
    bounds=box_for(frame,options)
    marks=orthographic_marks(frame,bounds,options)
    tier=top_marks(frame,bounds,options)
    threshold=value_range(options.get("lit_floor",.45),"Minimum original lit indicator light",0.,1.)
    data=observed_counts(frame,marks,threshold)
    all_marks=[p for stamped in marks.values() for p in stamped]
    outline,coverage,planes=chart_planes(frame,bounds,all_marks)
    return {
        "title":"Orthographic strip ledger","annotation":outline,"projection_receipts":data,
        "statistics":{**coverage,"recorded_receipts":len(data),
            "observed_total_ticks":sum(r["observed_ticks"] for r in data),
            "fully_observed_receipts":sum(not r["unread_sites"] for r in data)},
        "guidance":{"bounds_xyxy":bounds,"grid":list(frame.shape),"orientation":frame.metadata.orientation,
            "scale_mm":frame.metadata.mm_per_pixel,"projection_marks":marks,"tier_marks":tier,
            "lit_floor":threshold},
        "legend":"Reads physically lit count marks on three row receipts and three column receipts.",
    },planes


def top_tier_witness(current,source,options):
    original_grid(current,source)
    guide=options.get("projection_finding")
    bounds=box_for(source,options) if guide is None else valid_bounds(source,guide.get("bounds_xyxy"))
    if guide is not None and (guide.get("grid")!=list(source.shape) or guide.get("orientation")!=source.metadata.orientation):
        raise InputError("Use the saved detector geometry for these independent top-tier receipts.")
    settings=guide or options
    marks=top_marks(current,bounds,settings)
    threshold=value_range(settings.get("lit_floor",.45),"Minimum observed lit indicator level",0.,1.)
    data=observed_counts(current,marks,threshold)
    outline,coverage,planes=chart_planes(current,bounds,[p for strip in marks.values() for p in strip])
    return {
        "title":"Top tier witness","annotation":outline,"tier_receipts":data,
        "statistics":{**coverage,"observed_ticks":sum(row["observed_ticks"] for row in data),
            "measured_ray_sites":sum(row["measured_sites"] for row in data),
            "fully_observed_rays":sum(not row["unread_sites"] for row in data)},
        "legend":"Reports actual lower and upper lit counts in two independent top-tier receipts.",
    },planes


def native_receipt_line(frame,options):
    bounds=box_for(frame,options)
    left,top,right,bottom=bounds
    row=integer(options.get("row",int(round((top+bottom)/2))),"Original receipt row",top,bottom)
    cap=value_range(options.get("lit_floor",.45),"Minimum original lit tick light",0.,1.)
    coords=[(x,row) for x in range(left,right+1)]
    actual=native_ticks(frame,coords,cap)
    outline,coverage,planes=chart_planes(frame,[left,row,right,row],coords)
    return {
        "title":"Native receipt row","annotation":outline,"profile":actual,
        "statistics":{**coverage,"actual_lit_sites":sum(row["lit"] is True for row in actual)},
        "legend":"Reads raw indicator light and true detector support on a fixed receipt row.",
    },planes
