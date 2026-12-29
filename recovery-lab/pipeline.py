"""Local test, deploy and verify pipeline for the dedicated Minikube profile."""
import subprocess
import sys

import lab
import monitor


def run(*args):
    subprocess.run([sys.executable, *args], check=True, cwd=lab.ROOT)


def main():
    run("-m", "unittest", "discover", "-v")
    lab.guard()
    run("lab.py", "setup")
    monitor.install()
    for name in monitor.PORTS:
        lab.wait_for(lambda: lab.kube("get", "deployment/"+name, "-o",
                     "jsonpath={.status.availableReplicas}") == "1", 300)
    run("verify.py")
    run("report.py")


if __name__ == "__main__":
    main()
