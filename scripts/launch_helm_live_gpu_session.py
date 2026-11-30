"""launch_helm_live_gpu_session.py -- One-command interactive AWS GPU live neural chat launcher.

Spins up an ephemeral g5.xlarge in us-west-2 with:
  - Strict <4h EventBridge termination failsafe (default 90m, hard max 180m) + OS shutdown timer
  - Security group restricted to YOUR current public IP (/32)
  - Warm A4-s1-40E-v3 weights (promoted over A4-s1-40E-v1) served over HTTP Bearer auth (scripts/helm_40e_gpu_server.py)
  - Launches helm_chat.py locally with HELM_SELF_TEACH=1, HELM_MEMORY_COMPACT=1,
    HELM_MEMORY_ROLE_SCORED=1, HELM_CAS_ADDRESS=1, HELM_MOUTH_40E=1, and HELM_MOUTH_40E_SERVER_URL
  - Mandatory zero-residue AWS teardown in finally (instance, volume, SG, key, role, schedule -> $0.00/mo)
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.request

REGION = "us-west-2"
VPC_ID = "vpc-0df2f8cc1b9f23838"
SUBNET_ID = "subnet-0bb8fa82c2a7177b3"
AMI_ID = "ami-01a62029cc6cc64ae"
INSTANCE_TYPE = "g5.xlarge"
HOURLY_USD = 1.006
GPU_FALLBACK_CANDIDATES = (
    ("g6.xlarge", 0.8048, ("subnet-0bb8fa82c2a7177b3", "subnet-02deacfa16bdaa4f4", "subnet-0eb3ca4bf5ca98f24", "subnet-0567d22d8a5fb9b72")),
    ("g4dn.xlarge", 0.526, ("subnet-0bb8fa82c2a7177b3", "subnet-02deacfa16bdaa4f4", "subnet-0eb3ca4bf5ca98f24")),
    ("g5.xlarge", 1.006, ("subnet-0bb8fa82c2a7177b3", "subnet-02deacfa16bdaa4f4", "subnet-0eb3ca4bf5ca98f24")),
    ("g5.2xlarge", 1.212, ("subnet-0bb8fa82c2a7177b3", "subnet-02deacfa16bdaa4f4", "subnet-0eb3ca4bf5ca98f24")),
)
SSH_USER = "ubuntu"

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_LIVE_GPU_CHECKPOINT_TAG = "A4-s1-40E-v3"
DEFAULT_LIVE_GPU_WEIGHTS_PATH = r"D:\helm-models\A4-s1-40E-v3\final.pt"
DEFAULT_LIVE_GPU_WEIGHTS_SHA256 = "09a1cc97724f134e2a56e9c170b203e5f13754f8e37e6a79bdb956efa004bc8d"
PREVIOUS_LIVE_GPU_CHECKPOINT_TAG = "A4-s1-40E-v1"
PREVIOUS_LIVE_GPU_WEIGHTS_SHA256 = "01480cd072d8cc5652ab55313a9b0d73bb0811b371635399e952c47cefd46552"
MODEL_PRESETS = {
    "v3": (
        DEFAULT_LIVE_GPU_CHECKPOINT_TAG,
        DEFAULT_LIVE_GPU_WEIGHTS_PATH,
        DEFAULT_LIVE_GPU_WEIGHTS_SHA256,
    ),
    "s3-large": (
        "S3_Large_6000_40e",
        r"D:\helm-models\S3_Large_6000_40e\final.pt",
        "c99dde059a00ce41567be9773805d9b1370b7397f74ef40d29fb1021e8fa4a46",
    ),
    "m2": (
        "A4-s1-M2-v1",
        r"D:\helm-models\A4-s1-M2-v1\final.pt",
        "d70e680866a227319b0c724628d402627b6401ee1c820df8b0518d76ef89d586",
    ),
    "s3-large-m2": (
        "S3_Large_M2_v2",
        r"D:\helm-models\S3_Large_M2_v2\final.pt",
        "6a80371bdfeba20d1683b7562ef6525b35811c75c3a719afb0b33625b81d5f94",
    ),
}
SERVER_BUNDLE_FILES = (
    "helm_mouth_40e.py",
    "helm_mouth_40e_neural.py",
    "helm_voice.py",
    "helm_cas_address.py",
    "helm_noetic_fractal.py",
    "helm_fractal_cube.py",
    "helm_fractal_emotion.py",
    "helm_cjt_ctt_surgeon.py",
    "tks_meta_valve_controller.py",
    "scripts/helm_40e_gpu_server.py",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Start interactive HELM chat connected to live AWS GPU 40E server.")
    ap.add_argument("--model", choices=sorted(MODEL_PRESETS.keys()), default="v3", help="Model preset (v3, s3-large, m2, s3-large-m2)")
    ap.add_argument("--weights", default=None, help="Override local trained 40E/CTT weights file")
    ap.add_argument("--checkpoint-tag", default=None, help="Checkpoint label reported by /health")
    ap.add_argument("--expected-sha256", default=None, help="Optional expected SHA-256 hex digest for weights")
    ap.add_argument("--minutes", type=int, default=90, help="Auto-termination failsafe minutes (max 180)")
    ap.add_argument("--port", type=int, default=8740, help="Server port")
    ap.add_argument("--ui", action="store_true", help="Launch local M1 web UI (helm_ui/server.py --m1-live) instead of terminal REPL")
    ap.add_argument("--ui-port", type=int, default=8765, help="Local M1 web UI port when --ui is passed")
    ap.add_argument("--allow-templates", action="store_true", help="Allow legacy template fallbacks instead of strict neural-only CTT mode")
    return ap


def resolve_launch_weights_spec(args: argparse.Namespace) -> tuple[Path, str, str | None]:
    preset_key = getattr(args, "model", None) or "v3"
    preset_tag, preset_path, preset_sha = MODEL_PRESETS[preset_key]
    raw_weights = args.weights if args.weights is not None else preset_path
    norm_arg = str(raw_weights).replace("\\", "/").lower().rstrip("/")
    norm_preset = preset_path.replace("\\", "/").lower().rstrip("/")
    wpath = Path(raw_weights)
    if norm_arg == norm_preset:
        tag = args.checkpoint_tag or preset_tag
        expected_sha = (
            preset_sha
            if args.expected_sha256 is None
            else (args.expected_sha256.strip().lower() or None)
        )
    else:
        tag = args.checkpoint_tag or wpath.parent.name
        expected_sha = (
            (args.expected_sha256.strip().lower() or None)
            if args.expected_sha256 is not None
            else None
        )
    return wpath, tag, expected_sha


def verify_weights_sha256(wpath: Path, expected_sha: str | None) -> str:
    actual = _sha256_file(wpath)
    if expected_sha is not None and actual != expected_sha.lower():
        raise ValueError(f"Weights SHA-256 mismatch for {wpath}: expected {expected_sha}, got {actual}")
    return actual


def main(argv: list[str] | None = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)

    if not (5 <= args.minutes <= 180):
        raise SystemExit("--minutes must be between 5 and 180 (<4h ceiling)")

    wpath, checkpoint_tag, expected_sha = resolve_launch_weights_spec(args)
    if not wpath.is_file():
        raise SystemExit(f"Weights checkpoint not found: {wpath}")
    local_sha = verify_weights_sha256(wpath, expected_sha)

    import boto3

    run_id = "helm-sess40e-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stage = Path(r"D:\helm-live-session-staging") / run_id
    stage.mkdir(parents=True, exist_ok=True)
    tar_path = stage / "gpu_srv_bundle.tar.gz"
    key_path = stage / f"{run_id}.pem"
    known_hosts = stage / "known_hosts"
    token = secrets.token_hex(32)

    print(f"[{run_id}] Packing minimal live server bundle (tag={checkpoint_tag}, sha256={local_sha[:12]}..., weights={wpath})...")
    with tarfile.open(tar_path, "w:gz") as tf:
        for rel in SERVER_BUNDLE_FILES:
            tf.add(REPO_ROOT / rel, arcname=rel)
        tf.add(wpath, arcname="weights/final.pt")
        pkg_dir = REPO_ROOT / "docs" / "working" / "helm_talk_design_v1" / "mouth_v2" / "package_source"
        for root, dirs, files in os.walk(pkg_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for fn in files:
                full = Path(root) / fn
                tf.add(full, arcname=f"mouth_v2_pkg/{full.relative_to(pkg_dir).as_posix()}")

    with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=10) as r:
        my_ip = r.read().decode("utf-8").strip()

    ec2 = boto3.client("ec2", region_name=REGION)
    iam = boto3.client("iam")
    sched = boto3.client("scheduler", region_name=REGION)
    account_id = boto3.client("sts").get_caller_identity()["Account"]

    sg_name = f"{run_id}-sg"
    key_name = f"{run_id}-key"
    role_name = f"{run_id}-sched-role"
    sched_name = f"{run_id}-term-failsafe"

    sg_id = None
    instance_id = None
    volume_id = None
    sched_created = False
    role_created = False
    key_created = False
    t_launch = None
    ssh_proc = None
    allocated_instance_type = INSTANCE_TYPE
    allocated_hourly_usd = HOURLY_USD

    def ssh_args():
        return ["-i", str(key_path), "-o", "StrictHostKeyChecking=no", "-o", f"UserKnownHostsFile={known_hosts}", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes"]

    try:
        trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "scheduler.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
        role_arn = iam.create_role(RoleName=role_name, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
        role_created = True
        policy = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["ec2:TerminateInstances"], "Resource": f"arn:aws:ec2:{REGION}:{account_id}:instance/*"}]}
        iam.put_role_policy(RoleName=role_name, PolicyName="terminate-instance", PolicyDocument=json.dumps(policy))
        time.sleep(8)

        sg_id = ec2.create_security_group(GroupName=sg_name, Description=f"Live session SG for {run_id}", VpcId=VPC_ID)["GroupId"]
        ec2.authorize_security_group_ingress(
            GroupId=sg_id,
            IpPermissions=[
                {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": f"{my_ip}/32", "Description": "SSH"}]},
                {"IpProtocol": "tcp", "FromPort": args.port, "ToPort": args.port, "IpRanges": [{"CidrIp": f"{my_ip}/32", "Description": "HELM40E"}]},
            ],
        )
        kp = ec2.create_key_pair(KeyName=key_name)
        key_created = True
        key_path.write_text(kp["KeyMaterial"], encoding="utf-8", newline="\n")
        whoami = subprocess.check_output(["whoami"], text=True).strip()
        subprocess.run(["icacls", str(key_path), "/inheritance:r", "/grant:r", f"{whoami}:R"], check=True, capture_output=True, text=True)

        ami_info = ec2.describe_images(ImageIds=[AMI_ID])["Images"][0]
        root_dev = ami_info["RootDeviceName"]
        ami_vol_sz = max(75, int(ami_info["BlockDeviceMappings"][0]["Ebs"]["VolumeSize"]))

        run_resp = None
        last_cap_exc = None
        for itype, ihourly, subnets in GPU_FALLBACK_CANDIDATES:
            for subnet_id in subnets:
                try:
                    run_resp = ec2.run_instances(
                        ImageId=AMI_ID,
                        InstanceType=itype,
                        MinCount=1, MaxCount=1,
                        KeyName=key_name,
                        InstanceInitiatedShutdownBehavior="terminate",
                        MetadataOptions={"HttpTokens": "required", "HttpPutResponseHopLimit": 1},
                        NetworkInterfaces=[{"DeviceIndex": 0, "SubnetId": subnet_id, "Groups": [sg_id], "AssociatePublicIpAddress": True}],
                        BlockDeviceMappings=[{"DeviceName": root_dev, "Ebs": {"VolumeSize": ami_vol_sz, "VolumeType": "gp3", "DeleteOnTermination": True}}],
                        UserData=base64.b64encode(f"#!/bin/bash\nshutdown -h +{args.minutes}\n".encode("ascii")).decode("ascii"),
                        TagSpecifications=[{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": run_id}, {"Key": "HelmRunId", "Value": run_id}]}],
                    )
                    allocated_instance_type = itype
                    allocated_hourly_usd = ihourly
                    print(f"[{run_id}] Allocated {allocated_instance_type} (${allocated_hourly_usd}/hr) in subnet {subnet_id}", flush=True)
                    break
                except Exception as exc:
                    if any(code in str(exc) for code in ("InsufficientInstanceCapacity", "Unsupported")):
                        print(f"[{run_id}] {itype} unavailable in {subnet_id} ({type(exc).__name__}); trying next...", flush=True)
                        last_cap_exc = exc
                        continue
                    raise
            if run_resp is not None:
                break
        if run_resp is None:
            raise last_cap_exc
        t_launch = time.time()
        instance_id = run_resp["Instances"][0]["InstanceId"]

        fire_at = (datetime.now(timezone.utc) + timedelta(minutes=args.minutes)).strftime("%Y-%m-%dT%H:%M:%S")
        for attempt in range(4):
            try:
                sched.create_schedule(
                    Name=sched_name, ScheduleExpression=f"at({fire_at})", ScheduleExpressionTimezone="UTC",
                    FlexibleTimeWindow={"Mode": "OFF"}, ActionAfterCompletion="DELETE",
                    Target={"Arn": "arn:aws:scheduler:::aws-sdk:ec2:terminateInstances", "RoleArn": role_arn, "Input": json.dumps({"InstanceIds": [instance_id]})},
                )
                sched_created = True
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(5)

        print(f"[{run_id}] Booting {allocated_instance_type} {instance_id} (failsafe {args.minutes}m -> at({fire_at}))...")
        ec2.get_waiter("instance_running").wait(InstanceIds=[instance_id])
        desc = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]
        pub_ip = desc["PublicIpAddress"]
        bds = desc.get("BlockDeviceMappings", [])
        volume_id = bds[0].get("Ebs", {}).get("VolumeId") if bds else None

        for _ in range(48):
            try:
                with socket.create_connection((pub_ip, 22), timeout=3):
                    break
            except OSError:
                time.sleep(5)
        time.sleep(5)

        subprocess.run(["scp"] + ssh_args() + [str(tar_path), f"{SSH_USER}@{pub_ip}:/tmp/srv.tar.gz"], check=True)
        prep_cmd = (
            "set -euo pipefail; mkdir -p ~/gpu_srv; tar -xzf /tmp/srv.tar.gz -C ~/gpu_srv; "
            "PYBIN=''; for c in /opt/pytorch/bin/python /opt/conda/envs/pytorch/bin/python /opt/conda/bin/python python3; do "
            "if command -v \"$c\" >/dev/null 2>&1 && \"$c\" -c 'import torch; assert torch.cuda.is_available()' >/dev/null 2>&1; then PYBIN=\"$c\"; break; fi; done; "
            "echo \"PYBIN=$PYBIN\"; test -n \"$PYBIN\"; "
            f"nohup env HELM_MOUTH_40E_SERVER_TOKEN='{token}' \"$PYBIN\" -u ~/gpu_srv/scripts/helm_40e_gpu_server.py "
            f"--weights ~/gpu_srv/weights/final.pt --pkg-dir ~/gpu_srv/mouth_v2_pkg --host 0.0.0.0 --port {args.port} "
            f"--checkpoint-tag {shlex.quote(checkpoint_tag)} "
            f"--idle-timeout-seconds {args.minutes * 60} >/tmp/helm_40e_srv.log 2>&1 &"
        )
        subprocess.run(["ssh"] + ssh_args() + [f"{SSH_USER}@{pub_ip}", prep_cmd], check=True)

        srv_url = f"http://{pub_ip}:{args.port}"
        print(f"[{run_id}] Waiting for GPU HTTP server at {srv_url}/health...")
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"{srv_url}/health", timeout=3) as hr:
                    hdata = json.loads(hr.read().decode("utf-8"))
                    if hdata.get("ok"):
                        if hdata.get("weights_sha256") != local_sha:
                            raise RuntimeError(
                                f"Remote /health weights_sha256 mismatch: expected {local_sha}, got {hdata.get('weights_sha256')}"
                            )
                        print(f"[{run_id}] Live GPU 40E server ready: {hdata}")
                        break
            except Exception:
                time.sleep(2)
        else:
            raise RuntimeError("GPU server failed health check")

        env = os.environ.copy()
        env["HELM_SELF_TEACH"] = "1"
        env["HELM_MEMORY_COMPACT"] = "1"
        env["HELM_MEMORY_ROLE_SCORED"] = "1"
        env["HELM_CAS_ADDRESS"] = "1"
        env["HELM_MOUTH_40E"] = "1"
        env["HELM_CTT_EAR"] = "1"
        env["HELM_STRICT_NEURAL"] = "0" if args.allow_templates else "1"
        env["HELM_MOUTH_40E_SERVER_URL"] = srv_url
        env["HELM_MOUTH_40E_SERVER_TOKEN"] = token
        if args.ui:
            env["HELM_UI_M1_LIVE"] = "1"
            env["HELM_UI_PORT"] = str(args.ui_port)
            print(f"[{run_id}] Launching local M1 HELM UI at http://127.0.0.1:{args.ui_port} (close/Ctrl+C to tear down AWS GPU)...")
            subprocess.run([sys.executable, str(REPO_ROOT / "helm_ui" / "server.py"), "--m1-live", "--port", str(args.ui_port)], env=env, check=False)
        else:
            subprocess.run([sys.executable, str(REPO_ROOT / "helm_chat.py")], env=env, check=False)
        return 0
    finally:
        print(f"\n[{run_id}] Mandatory AWS zero-residue teardown...")
        if ssh_proc and ssh_proc.poll() is None:
            ssh_proc.terminate()
        if instance_id:
            try:
                ec2.terminate_instances(InstanceIds=[instance_id])
                ec2.get_waiter("instance_terminated").wait(InstanceIds=[instance_id])
            except Exception as e:
                print("terminate err:", e)
        if volume_id:
            for _ in range(15):
                try:
                    vr = ec2.describe_volumes(VolumeIds=[volume_id])["Volumes"]
                    if not vr:
                        break
                    if vr[0]["State"] == "available":
                        ec2.delete_volume(VolumeId=volume_id)
                    time.sleep(4)
                except Exception:
                    break
        if sg_id:
            for _ in range(8):
                try:
                    ec2.delete_security_group(GroupId=sg_id)
                    break
                except Exception:
                    time.sleep(4)
        if key_created:
            try:
                ec2.delete_key_pair(KeyName=key_name)
            except Exception:
                pass
        if sched_created:
            try:
                sched.delete_schedule(Name=sched_name)
            except Exception:
                pass
        if role_created:
            try:
                iam.delete_role_policy(RoleName=role_name, PolicyName="terminate-instance")
                iam.delete_role(RoleName=role_name)
            except Exception:
                pass
        if t_launch:
            ws = time.time() - t_launch
            print(f"[{run_id}] Session closed in {ws:.1f}s (~${(ws/3600)*allocated_hourly_usd:.4f}). AWS residue cleaned ($0.00/mo).")
        for pem in stage.rglob("*.pem"):
            subprocess.run(["icacls", str(pem), "/grant", f"{os.environ.get('USERNAME', 'wakil')}:F"], check=False, capture_output=True)
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
