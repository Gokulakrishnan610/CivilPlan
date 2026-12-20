# CivilPlan: train the plan-reading model

CivilPlan turns 2D house plans into 3D. This trains the model that looks at a scan, phone photo or hand
sketch and marks the **walls, doors, windows and stairs**. The training data is already in `data`.

Needs: Windows, NVIDIA RTX 5080, about 15 GB free disk, internet for the install, charger plugged in.

Extract the zip. Open the folder that contains `train.py`, click the address bar, type `powershell`, press
Enter. Paste these one at a time.

**1. Install**

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

```powershell
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
```

```powershell
uv venv --python 3.12
```

```powershell
uv pip install torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128
```

```powershell
uv pip install -r requirements.txt
```

**2. Check the GPU** (should print its name)

```powershell
.venv\Scripts\python.exe -c "import torch; print(torch.cuda.get_device_name(0))"
```

**3. Quick test** (should end with `CHECK OK`)

```powershell
.venv\Scripts\python.exe train.py --check
```

**4. Train** (a few hours; it shows the time left)

```powershell
.venv\Scripts\python.exe train.py
```

If it stops for any reason, paste the same command again. It continues from the last finished epoch.

**5. Send back `SEND_BACK.zip`**, which appears in this folder when it prints `DONE`.

If it says out of memory:

```powershell
.venv\Scripts\python.exe train.py --batch 4
```
