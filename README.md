# ODIRA Demo Hub — Steps 1 and 2

A small program for your computer. It receives messages from the 5-asset model,
saves them, and shows the five machines on a test page.
For each machine it also runs Ram sir's six-stage calculation (Step 2).

It runs the same way on **Windows** and **Mac**.

All data is **simulated demo data**. The test page is for you and your team,
not for visitors.

## What is in this folder

| File | What it is for |
|---|---|
| `hub.py` | The main program. |
| `start_hub.bat` | Windows: double-click to start the program. |
| `test_walk.bat` | Windows: double-click to send made-up test messages. |
| `run_checks.bat` | Windows: double-click to check that everything works. |
| `send_test.py` | Sends made-up messages, so you can test without the model. |
| `run_checks.py` | The checks. Prints PASS or FAIL. |
| `FOR_SOUMYA.md` | What to give to Soumya. |
| `engine.py` | Step 2: the calculation (index, days to limit, cost comparison, rules). |
| `registers` folder | The numbers the calculation uses. Copies of workbook tabs D1, D4, D5. |
| `run_d6_tests.py` | Runs Ram sir's test cases TC-01 to TC-06. |
| `run_d6_tests.bat` | Windows: double-click to run those test cases. |

## Start on Windows

1. Python must be installed. If it is not, get it from
   https://www.python.org/downloads/ and tick **"Add python.exe to PATH"** during install.
2. Unzip the folder. Right-click the zip and choose **Extract All**. Do not run it from inside the zip.
3. Double-click **start_hub.bat**. A black window opens. Leave it open.
4. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
5. If Windows Firewall asks, tick **Private networks** and click **Allow access**.
   Without this, the model cannot reach the computer.
6. Open this in your browser: **http://localhost:8080**

To stop the program, close the black window.

## Start on Mac

1. Unzip the folder.
2. Open the **Terminal** app.
3. Type `cd ` (with a space after it), drag the folder into the Terminal window, and press Enter.
4. Type `python3 hub.py` and press Enter.
5. If the Mac asks to allow incoming connections, click **Allow**.
6. Open this in your browser: **http://localhost:8080**

To stop the program, press **Control + C**.

## What you see when it starts

The window shows three things to give to Soumya:

- the address where the model sends messages,
- the address where the model checks for reset,
- the key.

## Test without the model

Keep the hub running.

- **Windows:** double-click **test_walk.bat**.
- **Mac:** in a second Terminal window, in the same folder, type `python3 send_test.py --walk`.

MTR-01 moves slowly from green (S0) to red (S4) on the test page.

You can also press the S0 to S4 buttons on the test page. This is the
on-screen backup if the model fails at the stall.

More test commands (Windows: use `py` in place of `python3`):

```
python3 send_test.py MTR-01 S3 --knob 43
python3 send_test.py MTR-01 S3 --wrong-key
```

The second one must be refused. That shows the key check works.

## Check everything at once

- **Windows:** double-click **run_checks.bat**.
- **Mac:** type `python3 run_checks.py`.

It should end with "39 of 39 checks passed". It uses its own empty data,
so it does not disturb your running hub.

## Step 2: the calculation

### What the page shows now

Each machine card shows its condition, index, days to limit and the rule that fired.
Click **Details** on a machine to see all six calculation stages for it.

- A machine shows **UNKNOWN** (grey) until a reading arrives, or if the model
  stops sending. It never shows green without a trusted reading.
- **Planned shutdown in ... days:** change the number and the cost comparison
  recalculates by itself.
- **Cost example:** choose the conveyor motor or the DRI plant numbers.
- **Trend speeds up:** this button appears on a machine at S3. It shows what
  happens when the fault grows faster (days to limit drop from 10 to 5).

### Run Ram sir's test cases (D6)

- **Windows:** double-click **run_d6_tests.bat**.
- **Mac:** type `python3 run_d6_tests.py`.

It prints PASS or FAIL for TC-01 to TC-06 and saves two files in this folder:

- `D6_test_report.txt` : the full report. Send this to Ram sir.
- `D6_column_G.csv` : the text for column G ("Actual Software Output") of tab D6.
  Open it in Excel and copy each row into the workbook.

Keep the workbook status as "Pending" until Ram sir reviews and signs off.

### Where the numbers live

The calculation has no answers typed into the code. It reads these files in
the `registers` folder:

| File | Same as workbook tab | What is inside |
|---|---|---|
| `d1_parameters.json` | D1 | Baseline and limit for each machine. |
| `d4_rules.json` | D4 | The 9 decision rules. |
| `d5_finance.json` | D5 | Cost inputs, the demo failure-chance table, the 5 options. |
| `demo_scenarios.json` | D6 readings | The readings used for each stage S0 to S4. |

If Ram sir changes a number in the workbook, change the same number in the
file, restart the hub, and run the D6 tests again.

Every Expo number is tagged **Illustrative / Uncalibrated**.

### Open points waiting for Ram sir

1. Gearbox (GBX-03) has no row in tab D1, so the page shows "NO D1 ENTRY" for it.
2. In TC-03 the shutdown is moved to 12 days. The demo failure-chance table
   stops at 10 days, and the limit is expected at 10 days. The engine blocks
   "wait" there. He should confirm this is what he wants.
3. The demo table says 12% for 7 days, but the conveyor example in D5 uses 15%.
   The engine uses the table (12%).
4. Readings for bearing, pump and filter are scaled from the motor readings.
   He may want to give his own.
5. The rolling window uses 3 readings because the demo series are short.
   D2 asks for 5 to 10 readings in the pilot.

## The key

- The key is made on your computer the first time you start the program.
- It is saved in `data/config.json` and shown in the window.
- Each computer makes its own key. The demo laptop's key is the one the model must use.
- Give it only to Soumya, directly. Do not post it in a group.
- To make a new key: stop the program, delete `data/config.json`, and start again.

## Keep the demo laptop's address fixed

The model sends to the laptop's address on the Wi-Fi (for example `192.168.1.23`).
If this address changes, the model cannot find the laptop.

- In the booth router's settings, reserve one address for the demo laptop.
- The model works only on **2.4 GHz** Wi-Fi. Make sure the router has it switched on.
- Use the same Wi-Fi name and password for testing and at the stall.
- Keep the booth Wi-Fi private, with a password. Do not let visitors join it.

## Clear all saved data

Stop the program and delete the file `data/hub.db`. Start again.
The key stays the same.

## What comes next

- Step 3: the visitor screen for the TV, and the case from alert to close.
- Step 4: WhatsApp messages.
- Later: the USB cable backup, for when Wi-Fi fails.
"# odira-labs-one" 
