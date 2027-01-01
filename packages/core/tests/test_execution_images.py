from redcell_core.engine.execution import DeviceHostBackend, LocalDeviceHostBackend, RemoteDockerBackend
from redcell_core.schemas import ExecutionSettings


def test_remote_backends_default_to_the_images_of_the_settings():
    cfg = ExecutionSettings()
    assert RemoteDockerBackend("203.0.113.7", "root").image == cfg.docker_image
    assert DeviceHostBackend("203.0.113.7", "root").image == cfg.mobile_docker_image
    assert LocalDeviceHostBackend().image == cfg.mobile_docker_image
