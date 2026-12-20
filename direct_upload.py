"""Direct Cloudinary video uploads. No local source video goes through GitHub."""
import base64
import json
import os
import re
import sys
import time
from pathlib import Path

def configure():
    parts = {k: os.getenv("CLOUDINARY_"+k.upper(), "").strip() for k in ("cloud_name","api_key","api_secret")}
    if not all(parts.values()):
        url = os.environ["CLOUDINARY_URL"].strip().strip("'\"").removeprefix("CLOUDINARY_URL=").strip().strip("'\"")
        if not url.startswith("cloudinary://"):
            raise RuntimeError("Cloudinary is not configured")
        os.environ["CLOUDINARY_URL"]=url
    else:
        os.environ.pop("CLOUDINARY_URL",None)
    import cloudinary
    if all(parts.values()):
        cloudinary.config(**parts)
    cloudinary.config(secure=True)
    return cloudinary.config()

def object_id(digest):
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid clip ID")
    return "baby-video-v1/"+digest

def forms():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    cfg=configure()
    from cloudinary.utils import api_sign_request
    ids = os.environ['CLIP_IDS'].split(',')
    if not 1 <= len(ids) <= 10 or len(set(ids)) != len(ids):
        raise ValueError("Expected 1-10 distinct assets")
    public = serialization.load_der_public_key(base64.b64decode(os.environ['CLIENT_PUBLIC'],validate=True))
    if not isinstance(public,rsa.RSAPublicKey) or public.key_size!=4096:
        raise ValueError('Invalid upload client')
    h=hashes.SHA256()
    oaep=padding.OAEP(mgf=padding.MGF1(h),algorithm=h,label=None)
    result={}
    for digest in ids:
        # Cloudinary's client-side upload form. No delete, overwrite, or account access.
        params=dict(public_id=object_id(digest),timestamp=int(time.time()),overwrite="false")
        form=dict(**params,signature=api_sign_request(params,cfg.api_secret),api_key=cfg.api_key,cloud=cfg.cloud_name)
        result[digest]=base64.b64encode(public.encrypt(json.dumps(form).encode(),oaep)).decode()
    Path("upload-forms.json").write_text(json.dumps(result))

if __name__=='__main__':
    try:
        forms()
    except Exception as exc:
        sys.exit("Cloudinary form preparation failed: "+type(exc).__name__)
