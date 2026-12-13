"""Opaque local QR images; payloads never reach a third-party renderer."""
import base64
import io
from PIL import Image,ImageDraw
from .vendor.qrcodegen import QrCode


def png_data_uri(text):
    if not isinstance(text,str) or not 1<=len(text)<=1024:
        raise ValueError('bounded QR text required')
    qr=QrCode.encode_text(text,QrCode.Ecc.MEDIUM)
    scale=5;border=4;size=qr.get_size()
    image=Image.new('RGB',((size+2*border)*scale,)*2,'white')
    draw=ImageDraw.Draw(image)
    for y in range(size):
        for x in range(size):
            if qr.get_module(x,y):
                a=(x+border)*scale;b=(y+border)*scale
                draw.rectangle((a,b,a+scale-1,b+scale-1),fill='black')
    buffer=io.BytesIO();image.save(buffer,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode('ascii')
