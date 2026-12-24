# Put a free demo online

This puts the tool on the internet at `https://YOURNAME.pythonanywhere.com`, filled with made-up data. It costs nothing.

**Never enter real client details in the demo.** It has no automatic backups and no extra login protection, and we have not confirmed which country the data is kept in.

## Set it up

1. Create a free account at [pythonanywhere.com](https://www.pythonanywhere.com/). Your username becomes part of the web address.
2. Open the **Web** tab and choose **Add a new web app**. Pick **Manual configuration** (not "Django"), then **Python 3.13**.
3. Open the **Consoles** tab and start a **Bash** console. Paste this and press Enter:

   ```bash
   git clone https://github.com/sharmavishal23/ERP.git && python3.13 ERP/demo/pythonanywhere.py
   ```

4. Wait for "Ready". Write down the password it shows. It is random and is not shown again.
5. Go back to the **Web** tab. Turn on **Force HTTPS**, then press the **Reload** button.
6. Open your address and sign in as `manager`, `sales`, `accounts` or `admin` with that password.

Share only the `sales`, `accounts` or `manager` name. All four use the same password, so give it only to people you trust, or change the `admin` password under **Settings** first.

## Keep it running

- **Once a month:** free web apps switch off after a month. Sign in to PythonAnywhere, open the **Web** tab and press the button that extends it.
- **Get the latest version:**

  ```bash
  cd ~/ERP && git pull && python3.13 demo/pythonanywhere.py
  ```

  Then press **Reload** on the Web tab. The demo's data and password stay the same.
- **Start again with fresh data and a new password.** This erases everything entered in the demo:

  ```bash
  python3.13 ~/ERP/demo/pythonanywhere.py --reset
  ```

  Then press **Reload**.

## What is different in the demo

- Renewal emails are never sent.
- Every page carries a "made-up data" banner, and search engines are asked not to list it.
- Space is limited to 512 MB, so avoid uploading many large files.

## If something goes wrong

- **"Create the web app first":** do step 2, then run the step 3 command again without the `git clone` part: `python3.13 ERP/demo/pythonanywhere.py`
- **The page shows an error:** press **Reload** once more. If it stays, open the **Error log** link on the Web tab; the last lines say what happened.
- **Sign-in shows "Forbidden":** make sure the address starts with `https://`.
