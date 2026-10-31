# Windows verification checklist (release candidate 1.3.2)

Use this checklist to verify one exact release candidate on a Windows PC before it is published.
It takes about 45 minutes. Everything uses **artificial files** (the example book and files made
by the steps below), never a real manuscript.

**How to record results.** Open Notepad and keep a running log as you work. For each step, write
the step number, **OK** or **PROBLEM**, and anything you noticed. When a step says "copy the
output", select the text in the Command Prompt or PowerShell window, copy it (Ctrl+C, or
right-click > Copy) and paste it into the log. Save the log and send it back with your results.
If a step fails, note it and carry on with the next steps.

**What counts as a problem:** a crash or a Python "Traceback"; a window that stops responding; a
result different from the expected one; a report saved when it should not be; any change to the
program's `example` folder; and above all **any PASS for files that were not read completely**.
Where this checklist says a clear ERROR is acceptable, an ERROR is not a problem.

Commands are shown in grey boxes. Copy them exactly, paste them into the window the step names,
and press Enter.

---

## 0. Before you start

**0.1** Note the Windows version: press **Windows key + R**, type `winver`, press Enter, and
copy the version line (for example "Version 24H2 (OS Build 26100.xxxx)") into the log.

**0.2** Note the Python and Tk versions: press the **Windows key**, type `cmd`, press Enter. In the
Command Prompt window run:

```
py -3 -c "import sys, tkinter; print(sys.version); print('Tk', tkinter.Tcl().eval('info patchlevel'))"
```

Copy the output into the log. If it says `'py' is not recognized`, run the same line with
`python` instead of `py -3`, and use `python` instead of `py -3` in every later step.

**0.3** Check the ZIP's fingerprint. In the same window run (if your browser renamed the file,
for example to `publishing-checker-v1.3.2 (1).zip`, use that name):

```
cd /d "%USERPROFILE%\Downloads"
certutil -hashfile publishing-checker-v1.3.2.zip SHA256
```

Copy the long hexadecimal line into the log. It must equal the SHA-256 given with the release
candidate. **If it differs, stop: this is a different file.**

**0.4** Extract it. In File Explorer, right-click the ZIP and choose **Extract All...**. Click
**Browse...**, choose your **Documents** folder, click **Select Folder**, then **Extract**.
In this checklist, **"the program folder"** is `Documents\publishing-checker-v1.3.2`: the folder
that contains `README.md` and the two `.bat` files. (If you find a folder of the same name inside
it, use the inner one.)

**0.5** Make a working copy of the example. In the program folder, right-click the `example`
folder and choose **Copy**. Open `Documents`, right-click an empty area, choose **Paste**, and
rename the copy to `pc test`. Steps 4 to 11 use `Documents\pc test`; the program's own `example`
folder must stay unchanged.

## 1. Run Example Check.bat

**1.1** In the program folder, double-click **`Run Example Check.bat`**. If Windows shows
"Windows protected your PC", click **More info**, then **Run anyway**, and note this in the log.

**1.2** Expected: a black window with two reports. The first ends with `RESULT: PASS`. The second
ends with `RESULT: DIFFERENCES` and lists **4** findings, `[D1]` to `[D4]` (a duplicated
paragraph, a dash changed to a hyphen in protected chapter 2, a missing paragraph in chapter 3,
and chapters 2 and 3 in the wrong order). The window waits with "Press any key to continue".
Copy the last 30 lines into the log, then press a key; the window closes.

**1.3** Running from inside the ZIP: double-click the ZIP file itself (don't extract it), open the
folder inside, and double-click `Run Example Check.bat` there. Expected: a message that the
program files were not found and that the ZIP must be extracted first (Windows may instead refuse
to run it, which is also fine). Press a key, and close the ZIP window.

## 2. Automated tests

**2.1** In File Explorer, open the program folder. Click the address bar, type `cmd` and press
Enter. A Command Prompt opens in the program folder. Run:

```
py -3 -B -m unittest discover -s tests -t .
```

**2.2** Expected after about 10-30 seconds: `Ran 283 tests`, then `OK (skipped=N)` with N between
3 and 5 (usually 4). Copy the last 5 lines into the log. The expected skips on Windows are:

- the test for a **missing** Tkinter (Tkinter is installed, so it does not apply);
- two Unix-only tests: a replaced report keeps its Unix file permissions, and Unix permission
  and special-file checks when saving;
- the symbolic-link test, unless Developer Mode is on (symbolic links need extra Windows
  privileges);
- the hard-link test, only if the folder is on a drive that cannot make hard links.

Anything that says `FAILED` or `ERROR` is a problem: copy the whole output into the log. To see
which tests were skipped, run the same command with ` -v` added at the end.

## 3. Real-window self-test

**3.1** In the same Command Prompt run the line below. Don't touch the mouse or keyboard while it
runs (about 30 seconds); windows open and close by themselves.

```
py -3 -B tools\gui_selftest.py
```

**3.2** Expected: the first line says `real window self-test` for version 1.3.2, the next lines
name your Windows, Python and Tk versions and a test folder whose name has spaces and accented
letters, then nine lines starting with `PASS`, and finally `9 passed, 0 failed.` Copy the whole
output into the log.

This drives the real window but answers the file dialogs itself. The native dialogs, the clipboard
and the window's appearance are checked by hand below.

## 4. The window: dialogs, clipboard and appearance

**4.1** Double-click **`Start Publishing Checker.bat`** in the program folder. Expected: a window
titled **Publishing Checker 1.3.2** (a black console window may stay behind it; leave it open).
Note whether all text is readable and nothing is cut off. Make the window larger and smaller: the
report area should grow and shrink with it.

**4.2** Click **Run check** with both boxes empty. Expected: the warning "Please choose both files
first." Click OK.

**4.3** Click the first **Browse...**. Expected: the normal Windows Open dialog titled "Choose the
manifest", whose file-type list offers "Manifest (JSON)" and "All files". Go to
`Documents\pc test`, choose `manifest.json` and click **Open**. The path appears in the first box.

**4.4** Click the second **Browse...**. Expected: the Open dialog titled "Choose the assembled
manuscript". Choose `assembled_clean.docx` in `Documents\pc test` and click **Open**.

**4.5** Click **Run check**. Expected within a few seconds: a green line starting "Result: PASS"
and the report in the large box. Scroll to the end: the last line is `RESULT: PASS`.

**4.6** Clipboard: drag the mouse across a few lines of the report and press **Ctrl+C**. Open
Notepad and press **Ctrl+V**: the same lines appear. Then click in the report and try typing:
nothing changes (the report is read-only). Close Notepad without saving.

**4.7** Cancelling a file dialog: click the first **Browse...** and then **Cancel**. Expected: the
path in the box is unchanged and the result is still shown.

Keep the window open for section 5.

## 5. Saving: save, cancel, overwrite, refuse

**5.1** Click **Save report...**. Expected: the Windows Save As dialog, showing `Documents\pc test`,
with the suggested name `assembled_clean - check report.txt`. Click **Cancel**. Expected: nothing
happens, and no report file appears in `Documents\pc test`.

**5.2** Click **Save report...** again and click **Save**. Expected: a message "Report saved to:"
with the full path. Open the file in Notepad: its last line is `RESULT: PASS`. Close Notepad.

**5.3** Click **Save report...** and **Save** with the same name. Expected: Windows asks whether to
replace the existing file. Click **No**: you are back in the dialog; click **Cancel**. Repeat and
this time click **Yes**. Expected: "Report saved to:", and in File Explorer the file's "Date
modified" is now the current time.

**5.4** Refusing to overwrite an input: click **Save report...**, open the `sources` folder, type
`chapter01.txt` as the file name, click **Save**, and **Yes** to replace. Expected: a "Report not
saved" message, "Refusing to save the report over an input file". Open
`Documents\pc test\sources\chapter01.txt` in Notepad: it still holds the chapter text, not a
report. Close Notepad without saving.

## 6. Input files changed after or during a check

**6.1** With the PASS from step 4.5 still shown, open `Documents\pc test\sources\chapter01.txt` in
Notepad, add the word `extra` at the end of the first paragraph, and save (Ctrl+S). Switch back to
the checker. Expected within about 2 seconds: the status line says "Input files changed after this
check - run the check again before relying on or saving it." and **Save report...** is greyed out.

**6.2** Click **Run check**. Expected: **DIFFERENCES FOUND**, a changed paragraph in chapter 1 with
`extra` marked by `[[ ]]`.

**6.3** In Notepad, remove `extra` again, save, and click **Run check**. Expected: PASS.

**6.4** Changed while the save dialog is open: click **Save report...**. While the Save As dialog
is open, add `extra` to `chapter01.txt` in Notepad again and save it. Back in the Save As dialog,
click **Save** (and **Yes** if asked to replace). Expected: "Report not saved", listing
`sources/chapter01.txt`. Then remove `extra`, save, and close Notepad.

**6.5** Changing the file choice: click **Run check** (PASS), then click at the end of the path in
the second box and type one extra letter. Expected: the status says "Files changed - click Run
check again." and **Save report...** is greyed out. Delete the extra letter and click
**Run check**: PASS.

## 7. Closing the window during a check

This needs a book that takes several seconds to check. The steps below create an artificial one
in `Documents\pc slow test`: random words, about 300,000 of them, with every paragraph edited.

**7.1** Press the **Windows key**, type `powershell`, press Enter. Copy **all** of the lines below
(from `@'` to `py -3 -`), paste them into the PowerShell window (right-click pastes), and press
Enter (press it again if nothing happens). If your computer has no `py` command, change the last
line to `'@ | python -`.

```
@'
import json, os, random
d = os.path.join(os.path.expanduser("~"), "Documents", "pc slow test")
os.makedirs(os.path.join(d, "sources"), exist_ok=True)
r = random.Random(1)
words = ["".join(r.choice("abcdefghijklmnoprstuvwy") for _ in range(r.randint(2, 9))) for _ in range(6000)]
chapters, book = [], []
for c in range(1, 11):
    paras = [" ".join(r.choice(words) for _ in range(100)) + "." for _ in range(300)]
    open(os.path.join(d, "sources", f"ch{c:02}.txt"), "w", encoding="utf-8").write("\n\n".join(paras))
    chapters.append({"heading": f"Chapter {c}", "source": f"sources/ch{c:02}.txt"})
    book.append(f"Chapter {c}")
    for p in paras:
        w = p.split()
        for _ in range(10):
            w[r.randrange(len(w))] = r.choice(words)
        book.append(" ".join(w))
json.dump({"manifest_version": 1, "sources_include_heading": False, "chapters": chapters},
          open(os.path.join(d, "manifest.json"), "w", encoding="utf-8"), indent=1)
open(os.path.join(d, "slow book.txt"), "w", encoding="utf-8").write("\n\n".join(book))
print("Created:", d)
'@ | py -3 -
```

Expected: `Created: C:\Users\...\Documents\pc slow test`.

**7.2** In the checker window, choose `Documents\pc slow test\manifest.json` and
`Documents\pc slow test\slow book.txt`, and click **Run check**. Expected: "Checking..." for
several seconds (about 10 on a typical computer), a busy mouse pointer over the window, and
**Run check** greyed out. While it checks, drag the window around and resize it: it must keep
redrawing. Then: **DIFFERENCES FOUND**, with "Differences: 3000" in the SUMMARY. Note roughly how
many seconds it took.

**7.3** Click **Run check** again and, while it says "Checking...", close the window with the
**X** in its top-right corner. Expected: the window closes at once without an error message, and
the black console window closes too. (If the console stays open showing an error, copy the error
into the log.)

**7.4** Double-click **`Start Publishing Checker.bat`** again to confirm it still opens normally,
then close it.

## 8. Spaces, accented letters and other scripts in folder names

**8.1** In File Explorer, open `Documents` and create a new folder named exactly
`Prüfung – Bücher 测试 (copy)` (copy the name from here; the dash is an en dash). Copy the
contents of `Documents\pc test` (the `sources` folder, `manifest.json`, `assembled_clean.docx` and
`assembled_with_problems.txt`) into it.

**8.2** In the checker window, choose the manifest and `assembled_clean.docx` from the new folder
and click **Run check**. Expected: PASS, and the "Manifest:" and "Assembled manuscript:" lines at
the top of the report show the folder name correctly. Save the report into the same folder:
"Report saved to:" shows the folder name correctly, and the file is there.

**8.3** Repeat with `assembled_with_problems.txt`: DIFFERENCES with 4 findings.

**8.4** The same from the command line. In File Explorer open the new folder, click the address
bar, type `cmd` and press Enter. Run these four lines (the first remembers this folder, so you
don't have to type its name):

```
set "HERE=%CD%"
cd /d "%USERPROFILE%\Documents\publishing-checker-v1.3.2"
py -3 -B -m publishing_checker "%HERE%\manifest.json" "%HERE%\assembled_clean.docx"
echo Exit code %ERRORLEVEL%
```

(If the program folder is somewhere else, change the second line.) Expected: the report ending
with `RESULT: PASS`, then `Exit code 0`. If the Chinese characters appear as boxes in the console,
that is only the console's font; note it.

## 9. Long paths

Windows limits ordinary paths to 260 characters unless "long paths" is switched on. Either outcome
below is acceptable; a PASS that leaves something out, or a crash, is not.

**9.1** In PowerShell, run these lines. They make a folder path of about 300 characters and copy
the working example into it (`robocopy` can handle long paths):

```
$long = "$env:USERPROFILE\Documents\pc long path" + ("\a folder name with forty characters each" * 6)
robocopy "$env:USERPROFILE\Documents\pc test" "$long" /E /NFL /NDL /NJH
"Path length: " + ($long + "\assembled_clean.docx").Length
```

**9.2** In the same PowerShell window run (change the first line if the program folder is
somewhere else):

```
cd "$env:USERPROFILE\Documents\publishing-checker-v1.3.2"
py -3 -B -m publishing_checker "$long\manifest.json" "$long\assembled_clean.docx"; "Exit code $LASTEXITCODE"
```

Expected **either** `RESULT: PASS` and `Exit code 0` (long paths are switched on), **or**
`RESULT: ERROR` and `Exit code 2` with a message naming a file that could not be read. Copy the
last 20 lines into the log.

**9.3** Clean up by running:

```
cmd /c rd /s /q "\\?\$env:USERPROFILE\Documents\pc long path"
```

## 10. Online-only cloud storage (OneDrive Files On-Demand)

If this PC does not use OneDrive (or another cloud drive that can keep files online-only), skip
this section and write "not applicable" in the log. Only the example files are used.

**10.1** In File Explorer, open your OneDrive folder (the cloud icon "OneDrive" in the left pane).
Copy `Documents\pc test` into it and rename the copy `pc cloud test`. Wait until every file in it
shows a green tick or a cloud in the "Status" column (synced).

**10.2** Make the files online-only: right-click `pc cloud test` and choose **Free up space**. The
files now show a blue cloud (they exist only online).

**10.3** While connected to the internet, check `pc cloud test\manifest.json` with
`pc cloud test\assembled_clean.docx` in the checker window. Expected: **either** PASS (OneDrive
downloaded the files as they were read; their icons turn green) **or** a clear ERROR naming a file
that could not be read. In the report's INPUTS CHECKED section, compare each file's listed size
with its size in File Explorer (right-click > Properties > "Size", not "Size on disk"): they must
match. (If the status then says the input files changed, note it and click **Run check** again:
OneDrive may have updated the files' details while downloading them.)

**10.4** Offline: right-click the folder and choose **Free up space** again. Disconnect from the
internet (switch Wi-Fi off or unplug the network cable), then click **Run check**. Expected: a
clear **ERROR** naming a file that could not be read; a PASS is acceptable only if the sizes match
as in 10.3 (Windows still had the files). **A PASS with fewer chapters or different sizes is a
serious problem.** Copy the first 40 lines of the report into the log.

**10.5** Reconnect to the internet, then delete `pc cloud test` from OneDrive.

## 11. Real Word files (new in 1.3.2)

These steps produce files with the real Word program, which the automated tests cannot do.

**11.1** Ordinary file: open `Documents\pc test\assembled_clean.docx` in Word, type a space at the
end of the last paragraph and delete it again, and use **File > Save As** to save it as
`assembled from word.docx` (type: Word Document) in the same folder. Close Word. Check
`manifest.json` with `assembled from word.docx`. Expected: a **plain PASS** (last line
`RESULT: PASS`, not "LIMITED COVERAGE"). If instead the report says "contains Word content that
the checker does not recognise", copy that whole note into the log: it matters for the next
version.

**11.2** Linked subdocument (master document): in Word, create a new blank document, type
`Sub text.` and save it as `pc sub.docx` in `Documents\pc test`, then close it. Create another new
blank document, choose **View > Outline**, click **Show Document**, then **Insert**, and pick
`pc sub.docx` (if Word asks about styles with the same name, answer **No to All**). Save it as
`pc master.docx` in `Documents\pc test` and close Word. Check `manifest.json` with
`pc master.docx`. Expected: **ERROR - CHECK INCOMPLETE** with a finding "Linked subdocument" that
explains how to unlink it. Other findings may be listed too; it must never be a PASS.

## 12. Finish

**12.1** Run `Run Example Check.bat` in the program folder once more: the same results as in
step 1.2 (this confirms the `example` folder is unchanged).

**12.2** Delete the test folders `Documents\pc test`, `Documents\pc slow test` and
`Documents\Prüfung – Bücher 测试 (copy)`.

**12.3** Save the Notepad log and send it back, with the Windows version (0.1), the Python and Tk
versions (0.2), the ZIP's SHA-256 (0.3), and OK or PROBLEM for every step.
