"""Collect the third-party notices a built app carries (``roomkit_assistant.third_party``).

Run it in the build's environment, before PyInstaller.
"""

from roomkit_assistant import third_party

if __name__ == "__main__":
    print(f"{third_party.write()} third-party notices in {third_party.BUNDLED}")
