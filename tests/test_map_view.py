import numpy as np
import pytest
from PIL import Image
from shapely.geometry import box

from app.jpeg_layout import compose, map_view, MAP_SIZE, NO_SLOPE_DATA, px

@pytest.mark.parametrize('shape',[(1600,300),(300,1600),(800,800)])
def test_full_frame_preserves_overlay_registration_and_scale(shape):
    bounds=(13000000,1700000,13024000,1740000)
    view,size,offset=map_view(bounds,shape)
    xstep=(view[2]-view[0])/MAP_SIZE[0]
    ystep=(view[3]-view[1])/MAP_SIZE[1]
    assert view[0]+offset[0]*xstep==pytest.approx(bounds[0])
    assert view[3]-offset[1]*ystep==pytest.approx(bounds[3])
    assert view[0]+(offset[0]+size[0])*xstep==pytest.approx(bounds[2])
    assert view[3]-(offset[1]+size[1])*ystep==pytest.approx(bounds[1])
    assert xstep==pytest.approx((bounds[2]-bounds[0])/size[0])
    assert ystep==pytest.approx((bounds[3]-bounds[1])/size[1])


def test_custom_map_marks_missing_slope_inside_boundary(tmp_path):
    bounds=(13000000,1700000,13001000,1701000)
    canvas=np.array([[1,0],[1,0]],dtype='uint8')
    _,size,offset=map_view(bounds,canvas.shape)
    target=tmp_path/'partial.jpg'
    result=compose(canvas,bounds,'slope','Custom boundary: Test',target,custom_boundary=box(*bounds))

    with Image.open(target) as image:
        gap=image.getpixel((px(73)+offset[0]+3*size[0]//4,px(63)+offset[1]+size[1]//2))
        assert gap==pytest.approx(NO_SLOPE_DATA,abs=3)
    assert len(result['areas_ha'])==6
    assert result['total_ha']==pytest.approx(result['areas_ha'][0])
