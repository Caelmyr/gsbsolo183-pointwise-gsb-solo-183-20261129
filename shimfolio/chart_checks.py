"""Independent scan-receipt panel, band and substrate inspections."""
import numpy as np
from scipy.ndimage import label

from .colour import luminance_from_frame,rgb_lab
from .cover import summaries,share
from .spatial import read_polygon
from .projection_witness import box_for,box_members,original_grid,valid_bounds
from .values import InputError,integer,rounded,value_range


def panel_cutoff(params):
    return value_range(params.get("panel_cutoff",.48),"Bright receipt panel reference light",0.,1.)


def observed_panel(intensity,valid,scope,threshold):
    measured=intensity[scope&valid]
    if len(measured):
        a,b,c=np.percentile(measured,[10,50,90])
        center,span=rounded(b,7),rounded(c-a,7)
    else:
        center=span=None
    return {"panel_sites":int(scope.sum()),"measured_sites":len(measured),
            "original_coverage":share(len(measured),scope.sum()),"bright_original_sites":int((measured>=threshold).sum()),
            "median_light":center,"central_light_span":span}


def chart_patch(frame,params,bounds,title,stored=False):
    scope,outline=box_members(frame.shape,bounds)
    light,valid=luminance_from_frame(frame)
    actual=scope&valid
    threshold=panel_cutoff(params)
    report={"title":title,"annotation":outline,"statistics":observed_panel(light,valid,scope,threshold),
            "legend":"Reads the receipt substrate at fixed original positions."}
    if stored:
        report["guidance"]={"bounds_xyxy":bounds,"grid":list(frame.shape),"orientation":frame.metadata.orientation,
            "scale_mm":frame.metadata.mm_per_pixel,"panel_cutoff":threshold}
    return report,{"main":np.where(actual,light,np.nan),"support":actual,"selection":actual&(light>=threshold),
                   "uncertain":scope&~valid}


def panel_ledger(frame,params):
    return chart_patch(frame,params,box_for(frame,params),"Receipt panel ledger",True)


def panel_repeat(frame,params):
    saved=params.get("panel_finding")
    if saved is None:
        return chart_patch(frame,params,box_for(frame,params),"Receipt panel repeat")
    if saved.get("grid")!=list(frame.shape) or saved.get("orientation")!=frame.metadata.orientation:
        raise InputError("Use the exact raster of the saved receipt panel.")
    return chart_patch(frame,saved,valid_bounds(frame,saved.get("bounds_xyxy")),"Receipt panel repeat")


def panel_bands(frame,params):
    bounds=box_for(frame,params)
    scope,outline=box_members(frame.shape,bounds)
    light,valid=luminance_from_frame(frame)
    left,top,right,bottom=bounds
    stride=integer(params.get("band_px",10),"Original receipt band depth",1,100)
    threshold=panel_cutoff(params)
    bands=[]
    for y in range(top,bottom+1,stride):
        stop=min(y+stride,bottom+1)
        patch=np.s_[y:stop,left:right+1]
        bands.append({"original_start_row":y,"original_end_row":stop-1,
                      **observed_panel(light[patch],valid[patch],scope[patch],threshold)})
    observed=scope&valid
    return {
        "title":"Receipt panel bands","annotation":outline,"bands":bands,
        "statistics":{"original_bands":len(bands),"observed_sites":int(observed.sum())},
        "legend":"Reports measured reflected light by fixed receipt bands.",
    },{"main":np.where(observed,light,np.nan),"support":observed,"selection":observed&(light>=threshold)}


def print_spots(frame,params):
    outline,scope=read_polygon(params.get("points"),frame.shape)
    light,valid=luminance_from_frame(frame)
    observed=scope&valid
    limit=value_range(params.get("print_floor",.23),"Original maximum dark print light",0.,1.)
    dark=observed&(light<=limit)
    groups,n=label(dark)
    min_size=integer(params.get("minimum_pixels",6),"Minimum print spot area",1,16000)
    report=summaries(groups,light,frame.metadata.mm_per_pixel,min_size,120)
    return {"title":"Native receipt spot groups","annotation":outline.tolist(),"components":report,
        "statistics":{"observed_sites":int(observed.sum()),"dark_print_sites":int(dark.sum()),"groups":n,"listed":len(report)},
        "legend":"Groups dark print only where the original receipt exists."}, {
        "main":np.where(observed,light,np.nan),"support":observed,
        "selection":np.isin(groups,[row["patch"] for row in report]),"uncertain":scope&~valid}


def panel_cells(frame,params):
    outline,scope=read_polygon(params.get("points"),frame.shape)
    actual=scope&frame.valid
    lab=rgb_lab(frame.rgb)
    width=integer(params.get("cell_px",14),"Native receipt cell size",3,120)
    pane=np.full(frame.shape,np.nan)
    cells=[]
    for y in range(0,frame.shape[0],width):
        for x in range(0,frame.shape[1],width):
            block=np.s_[y:y+width,x:x+width]
            keep=actual[block]
            samples=lab[block][keep]
            if not len(samples):
                continue
            representative=np.median(samples,axis=0)
            pane[block][keep]=representative[0]
            cells.append({"original_x":x,"original_y":y,"kept_sites":len(samples),
                          "median_lab":[rounded(q,7) for q in representative]})
    return {
        "title":"Receipt panel colour cells","annotation":outline.tolist(),"cells":cells,
        "statistics":{"valid_cells":len(cells),"observed_sites":int(actual.sum())},
        "legend":"Uses actual support for measured colour at fixed receipt positions.",
    },{"main":pane,"support":actual,"selection":actual}


def panel_change(first,second,params):
    original_grid(first,second)
    outline,scope=read_polygon(params.get("points"),first.shape)
    a,va=luminance_from_frame(first)
    b,vb=luminance_from_frame(second)
    actual=scope&va&vb
    shift=np.where(actual,b-a,np.nan)
    cutoff=value_range(params.get("panel_change",.085),"Minimum panel light shift",.001,1.)
    increase=actual&(shift>=cutoff)
    decrease=actual&(shift<=-cutoff)
    return {
        "title":"Paired receipt panel change","annotation":outline.tolist(),
        "statistics":{"same_native_sites":int(actual.sum()),"original_coverage":share(actual.sum(),scope.sum()),
                      "brighter_sites":int(increase.sum()),"darker_sites":int(decrease.sum()),
                      "mean_observed_shift":rounded(shift[actual].mean(),7) if actual.any() else None},
        "legend":"Keeps actual brightening and darkening of the receipt stock in separate layers.",
    },{"main":shift,"support":actual,"selection":increase,"unusual":decrease,"uncertain":scope&~actual}
