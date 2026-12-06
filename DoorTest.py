from DoorMotorCtrl import DoorMotorCtrl


def main():
    DoorMotorCtrl.rotate(angle=-120, rpm=20)
    DoorMotorCtrl.rotate(angle=120, rpm=20)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
        raise SystemExit(130)
