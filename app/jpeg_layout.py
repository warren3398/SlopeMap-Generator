"""Slope-map style JPEG page, composed with bounded RGB image buffers."""
from pathlib import Path
import importlib.util

import numpy as np
from PIL import Image,ImageDraw,ImageFont
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from .layout_units import SCALE,PAGE_SIZE,px,LayoutDraw
from .hillshade import background as hillshade_background
from .coast import paint_ocean,draw_shoreline,OCEAN,SHORELINE,CREDIT as COAST_CREDIT

from .export_styles import STYLES,RANGES

LAYOUT_VERSION='4k-r2-ocean-v11-boundary'
GREEN='#005b3c'
INK='#202d27'
LINE='#b6c0b9'
PALE='#e8eee9'
NO_SLOPE_DATA=(223,218,234)


def draw_north_arrow(draw):
    """Reference-style north arrow: open white west half, solid black east half."""
    draw.rectangle((1836,112,1972,306),fill='white')
    draw.text((1904,138),'N',font=_font(27,True),fill='black',anchor='mm')
    draw.polygon([(1904,170),(1846,288),(1904,259),(1962,288)],fill='black')
    draw.polygon([(1904,187),(1859,274),(1904,252)],fill='white')


def class_areas(canvas,bounds,class_count):
    """Equal-area hectares of classified pixels; vector boundary detail is estimated."""
    rows,columns=canvas.shape
    left,bottom,right,top=bounds
    transform=Transformer.from_crs(3857,6933,always_xy=True)
    y=np.linspace(top,bottom,rows+1)
    _,equal_y=transform.transform(np.full(rows+1,left),y)
    x0,_=transform.transform(left,(bottom+top)/2)
    x1,_=transform.transform(right,(bottom+top)/2)
    row_ha=np.abs(np.diff(equal_y))*abs(x1-x0)/columns/10000
    hectares=np.zeros(class_count+1,dtype='float64')
    for row,area in zip(canvas,row_ha):
        hectares+=np.bincount(row,minlength=class_count+1)[:class_count+1]*area
    return hectares[1:]


def _font(size,bold=False):
    size=px(size)
    name='DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    paths=[Path('/usr/share/fonts/truetype/dejavu')/name]
    spec=importlib.util.find_spec('matplotlib')
    if spec and spec.origin:
        paths.append(Path(spec.origin).parent/'mpl-data/fonts/ttf'/name)
    for path in paths:
        if path.exists():return ImageFont.truetype(str(path),size)
    return ImageFont.load_default(size=size)


def scale_bar(bounds,image_width,max_pixels=320):
    """A nice ground distance at the map centre, adjusted for Mercator distortion."""
    from math import floor,log10
    from pyproj import Geod
    left,bottom,right,top=bounds
    x,y=(left+right)/2,(bottom+top)/2
    to_geo=Transformer.from_crs(3857,4326,always_xy=True)
    longitude,latitude=to_geo.transform(x,y)
    geod=Geod(ellps='WGS84')
    units_per_pixel=(right-left)/image_width
    def distance(pixels):
        end_longitude,end_latitude=to_geo.transform(x+pixels*units_per_pixel,y)
        return geod.inv(longitude,latitude,end_longitude,end_latitude)[2]
    maximum=distance(max_pixels)
    magnitude=10**floor(log10(maximum))
    metres=max(value*magnitude for value in (1,2,5) if value*magnitude<=maximum)
    low,high=0.,float(max_pixels)
    for _ in range(30):
        middle=(low+high)/2
        if distance(middle)<metres:low=middle
        else:high=middle
    divisor,unit=(1000,'km') if metres>=1000 else (1,'m')
    return {'metres':metres,'pixels':(low+high)/2,'labels':['0',f'{metres/divisor/2:g}',f'{metres/divisor:g} {unit}']}


def draw_scale_bar(draw,bounds,image_width):
    bar=scale_bar(bounds,image_width)
    x,y,width=120,1740,bar['pixels']
    # Reserved bottom margin of the map frame; no map polygons are covered.
    panel_right=max(x+width+draw.textlength(bar['labels'][-1],font=_font(20))/2+12,x+draw.textlength('Scale at map center',font=_font(15))+12)
    draw.rectangle((102,1700,panel_right,1776),fill='white')
    for segment in range(4):
        draw.rectangle((x+width*segment/4,y,x+width*(segment+1)/4,y+12),fill=INK if segment%2==0 else 'white')
    draw.rectangle((x,y,x+width,y+12),outline=INK,width=2)
    for fraction,label in zip((0,.5,1),bar['labels']):
        at=x+width*fraction
        draw.line((at,y-4,at,y+16),fill=INK,width=2)
        draw.text((at,y-10),label,font=_font(20),fill=INK,anchor='ms')
    draw.text((x,y+28),'Scale at map center',font=_font(15),fill=INK,anchor='lm')


MAP_SIZE=(px(1949),px(1715))


def map_view(bounds,shape):
    """Expand map bounds to fill the frame, preserving the overlay's pixel registration."""
    scale=min((MAP_SIZE[0]-px(145))/shape[1],(MAP_SIZE[1]-px(165))/shape[0])
    size=(max(1,round(shape[1]*scale)),max(1,round(shape[0]*scale)))
    offset=((MAP_SIZE[0]-size[0])//2,(MAP_SIZE[1]-size[1])//2)
    left,bottom,right,top=bounds
    xstep=(right-left)/size[0];ystep=(top-bottom)/size[1]
    west=left-offset[0]*xstep;north=top+offset[1]*ystep
    view=(west,north-MAP_SIZE[1]*ystep,west+MAP_SIZE[0]*xstep,north)
    return view,size,offset


def compose(canvas,bounds,layer,title,target,boundary_ha=None,hillshade_sources=None,custom_boundary=None):
    styles=STYLES[layer]
    areas=class_areas(canvas,bounds,len(styles))
    total=float(areas.sum())
    coverage=100*total/boundary_ha if boundary_ha else None
    if coverage is not None and coverage<50:
        raise ValueError(f'Existing slope source covers only {coverage:.1f}% of the selected area. Complete slope source data is needed for this export.')
    page=Image.new('RGB',PAGE_SIZE,'white')
    draw=LayoutDraw(page)
    draw.rectangle((34,26,2966,1852),outline='#59645d',width=3)
    draw.rectangle((70,60,2024,1780),outline=LINE,width=3)

    view_bounds,size,offset=map_view(bounds,canvas.shape)
    background,imagery_credit=hillshade_background(view_bounds,MAP_SIZE,sources=hillshade_sources)
    opacity=179 if background is not None else 255
    palette=[(255,255,255,0)]+[tuple(rgb)+(opacity,) for _,_,rgb in styles]
    if custom_boundary is not None:
        transform=from_bounds(*bounds,canvas.shape[1],canvas.shape[0])
        footprint=rasterize([custom_boundary],out_shape=canvas.shape,transform=transform)
        canvas=canvas.copy()
        canvas[(footprint!=0)&(canvas==0)]=len(palette)
        del footprint
        palette.append(NO_SLOPE_DATA+(255,))
    palette=np.array(palette,dtype='uint8')
    overlay=Image.fromarray(palette[canvas]).resize(size,Image.Resampling.NEAREST)
    if background is None:background=Image.new('RGB',MAP_SIZE,'white')
    shoreline=paint_ocean(background,view_bounds)
    image=background.convert('RGBA')
    image.alpha_composite(overlay,dest=offset)
    draw_shoreline(image,view_bounds,shoreline,width=px(2))
    if custom_boundary is not None:
        west,south,east,north=view_bounds
        polygons=(custom_boundary,) if custom_boundary.geom_type=='Polygon' else custom_boundary.geoms
        boundary_draw=ImageDraw.Draw(image)
        for polygon in polygons:
            for ring in (polygon.exterior,*polygon.interiors):
                points=[((x-west)*image.width/(east-west),(north-y)*image.height/(north-south))
                        for x,y,*_ in ring.coords]
                boundary_draw.line(points,fill=INK,width=px(3))
    del background,overlay
    page.paste(image,(px(73),px(63)),image)
    imagery_credit=imagery_credit+' | '+COAST_CREDIT
    credit_size=18
    while draw.textlength(imagery_credit,font=_font(credit_size))>1929 and credit_size>11:credit_size-=1
    draw.text((78,1810),imagery_credit,font=_font(credit_size),fill=INK,anchor='lm')
    draw.text((78,1836),'Classification overlay: 70% opacity' if opacity==179 else 'Classification overlay: full opacity',font=_font(18),fill=INK,anchor='lm')
    draw_scale_bar(draw,view_bounds,image.width/SCALE)
    del image
    draw_north_arrow(draw)

    x0,x1=2092,2928
    mid=(x0+x1)//2
    def band(y,height,text):
        draw.rectangle((x0,y,x1,y+height),fill=GREEN)
        draw.text((mid,y+height//2),text,font=_font(31,True),fill='white',anchor='mm')
    band(60,142,layer.upper()+' MAP')
    lines=[line.strip().upper() for line in title.splitlines() if line.strip()]
    spacing=30
    first_y=263-(len(lines)-1)*spacing/2
    for index,label in enumerate(lines):
        size=40 if len(lines)==1 else 30 if len(lines)==2 else 26
        while draw.textlength(label,font=_font(size,True))>794 and size>10:size-=1
        draw.text((mid,first_y+index*spacing),label,font=_font(size,True),fill=INK,anchor='mm')
    band(312,72,layer.upper()+' CLASS LEGEND')
    y=408
    for code,description,rgb in styles:
        draw.rectangle((2120,y+4,2168,y+40),fill=tuple(rgb),outline='#a4afa7')
        draw.text((2188,y+22),code,font=_font(22,True),fill=INK,anchor='lm')
        size=22
        while draw.textlength(description,font=_font(size))>550 and size>16:size-=1
        if layer=='slope':
            draw.text((2230,y+22),RANGES[code],font=_font(25),fill=INK,anchor='lm')
            draw.text((2472,y+22),description,font=_font(23),fill=INK,anchor='lm')
        else:
            draw.text((2322,y+22),description,font=_font(size),fill=INK,anchor='lm')
        y+=72 if layer=='slope' else 44

    draw.line((2120,y+4,2910,y+4),fill=LINE,width=1)
    draw.rectangle((2120,y+18,2168,y+50),fill=OCEAN,outline=SHORELINE)
    draw.text((2188,y+34),'Ocean',font=_font(23),fill=INK,anchor='lm')
    draw.line((2120,y+90,2168,y+90),fill=SHORELINE,width=3)
    draw.text((2188,y+90),'Shoreline',font=_font(23),fill=INK,anchor='lm')
    if custom_boundary is not None:
        draw.rectangle((2490,y+16,2538,y+49),fill=NO_SLOPE_DATA,outline=INK,width=2)
        draw.text((2558,y+33),'No slope data',font=_font(23),fill=INK,anchor='lm')
        draw.line((2490,y+90,2538,y+90),fill=INK,width=3)
        draw.text((2558,y+90),'Uploaded boundary',font=_font(23),fill=INK,anchor='lm')
    y+=112
    summary_y=y+24
    band(summary_y,72,layer.upper()+' CLASS SUMMARY')
    table_y=summary_y+96
    columns=[2092,2252,2582,2928]
    centers=[(a+b)//2 for a,b in zip(columns,columns[1:])]
    def row(y,height,values,fill='white',bold=False):
        draw.rectangle((x0,y,x1,y+height),fill=fill,outline='#d8e0da',width=2)
        for x in columns[1:-1]:draw.line((x,y,x,y+height),fill='#d8e0da',width=2)
        for x,value in zip(centers,values):draw.text((x,y+height//2),str(value),font=_font(23 if bold else 22,bold),fill=INK,anchor='mm')
    row(table_y,54,['CLASS','AREA (HA)','AREA (%)'],PALE,True)
    table_y+=54
    for (code,_,_),area in zip(styles,areas):
        height=58 if layer=='slope' else 36
        row(table_y,height,[code,f'{area:,.2f}',f'{area/total*100 if total else 0:.2f}'])
        table_y+=height
    row(table_y,54,['TOTAL',f'{total:,.2f}','100.00' if total else '0.00'],PALE,True)
    info_y=1588 if layer=='slope' else table_y+78
    band(info_y,80,'MAP INFORMATION')
    draw.text((2108,info_y+99),'CRS: EPSG:3857 | Source: Slope GeoPackage',font=_font(19),fill=INK,anchor='lm')
    draw.text((2108,info_y+127),f'Classified area: {total:,.2f} ha (raster estimate; equal-area)',font=_font(18),fill=INK,anchor='lm')
    if coverage is not None:
        draw.text((2108,info_y+155),f'Source coverage: {min(coverage,100):.1f}% of selected boundary',font=_font(18),fill=INK,anchor='lm')
    page.save(target,format='JPEG',quality=95,subsampling=0,dpi=(300,300))
    return {'areas_ha':areas.tolist(),'total_ha':total,'area_method':'equal-area classified raster estimate'}
