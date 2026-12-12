"""Commit one JPEG and schedule inference from a successfully published frame."""
import os
import tempfile
from pathlib import Path

def save_frame(root, store, worker, camera, event, index, source, data):
    path=root/camera/event/f"{index:02d}.jpg"
    if store:
        store.begin_upload(path.parent,source)
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
            temporary=Path(handle.name)
            handle.write(data)
        try:
            os.link(temporary,path)
            status=201
        except FileExistsError:
            if path.read_bytes()!=data:
                raise ValueError("frame_already_exists")
            status=200
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    if store:
        store.remember_photo(camera, event, path)
    if worker:
        worker.frame_arrived(path)
    return status,path
