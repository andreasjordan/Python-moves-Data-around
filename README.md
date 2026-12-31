# Python moves Data around

This repository provides infrastructure as code, sample data and demo code to show how Python can move data around. It is intended to show the strengths and possibilities of Python as an ETL tool.

This is the siblings project for [PowerShell moves Data around](https://github.com/andreasjordan/PowerShell-moves-Data-around). It does the same things - only using Python instead of PowerShell.

I will present this at the [IT-Tage 2026 in Frankfurt](https://www.ittage.informatik-aktuell.de/programm) in my session [Einfach statt komplex: Datenbankintegration mit PowerShell und Python](https://www.ittage.informatik-aktuell.de/programm/2026/einfach-statt-komplex-datenbankintegration-mit-powershell-und-python.html).


## Setup the environment

Currently, I do it "quick and dirty".

**The setup installs into WSL2 and into this repository. It installs nothing on your machine and
changes nothing about how your machine is configured.** What your machine needs is yours to install,
and the four things below are the whole list. `00_check_host.ps1` checks them, names every one that
is missing together with the command that installs it, and changes nothing — run it whenever you
like, and `01_setup.ps1` runs it first anyway:

```
.\00_check_host.ps1
```

**1. Python on Windows.** The notebooks run on Windows. Use the same interpreter for installing
packages, running the setup and starting Jupyter. The Windows checks passed with Python 3.15.3.

**2. The packages.**

```
python -m pip install -r requirements-windows.txt
```

`requirements.txt` is the list both sides share; `requirements-windows.txt` includes it and adds
`notebook`, which only Windows needs. The packages are unpinned. The setup uses the Python on
your PATH. If you use a virtual environment, activate it in each new terminal first.

**3. The "SQL Server ODBC driver".** pip cannot install this one:
- https://learn.microsoft.com/sql/connect/odbc/
- https://go.microsoft.com/fwlink/?linkid=2358430

Oracle needs nothing of that kind: `oracledb` runs in "thin mode" and speaks the Oracle network
protocol itself, so there is no Oracle Instant Client to install.

**4. WSL2**, with a default distribution — see [Install WSL2](#install-wsl2) below. Everything else
the setup needs goes inside it, and you can throw it away and start again at any time.

I use VS Code to work with Jupyter Notebooks.



## Supported data sources and targets

- Microsoft SQL Server
- Oracle database
- PostgreSQL
- MongoDB
- Apache Kafka, served by Redpanda
- Microsoft Excel
- XML files
- GPX files, GeoJSON files
- JPEG files, as binary data in the database itself



## Repository layout

| Path | Content |
| --- | --- |
| `00_check_host.ps1` | Checks that this machine has what the setup will not install, and names anything missing. Changes nothing, so it is safe to run at any time. |
| `01_setup.ps1` … `06_test_connections.py` | The setup steps. `01_setup.ps1` runs all of them. It builds the environment; it does not start a demo. |
| `07_check_ports.ps1` | Not a setup step. Checks whether Windows can reach the container ports, for when something cannot connect. |
| `requirements.txt`, `requirements-windows.txt` | The list of Python packages, and the Windows-only addition to it. |
| `start_demo.ps1` | Starts the containers and keeps them running. This is what you run before a demo. |
| `data/` | One directory per scenario for the sample data. The generated and downloaded files are not part of the repository. |
| `demo/` | The demo notebooks, plus the helper modules a notebook imports. |
| `docker/` | The compose file, the database init scripts and the PhotoService application. |
| `lib/` | The functions that do the actual work. See [lib/README.md](lib/README.md) for an overview. |
| `verify/` | Scripts that check the notebooks still do what they claim, against the running containers. Not a test suite and not part of the setup — see [verify/README.md](verify/README.md). Run `python verify/invoke_verify.py` when you want to know that everything still works. |
| `COPY-TEXT-OR-BINARY.md` | PostgreSQL's `COPY` has a text format and a binary one. The functions here use text. [This page](COPY-TEXT-OR-BINARY.md) shows the two side by side, in Python and in PowerShell, with what was measured. |
| `measure/` | The script that produced the numbers on that page. Run `python measure/copy_text_or_binary.py` against the running containers to get them for your own machine. |



## Running the demos

The notebooks are **not meant to be executed as a whole**. They are meant to be opened in Visual Studio
Code and then run cell by cell, so that you can look at the data and the results at every step. The
markdown cells in between are the story.

The notebooks are stored with their outputs cleared, so you run them to see the results — the same as
on the PowerShell side, which has never had output to read.

A notebook expects the working directory to be `demo/`, which is what VS Code and Jupyter do by
default. That is how `sys.path.append(str(Path("../lib").resolve()))` finds the functions in `lib/`.



## Demo scenarios

### Timesheets

- Setup: Excel files will be created from sample data
- Excel files will be read into a pandas DataFrame
- Three ways to insert a row are compared: building the statement as a string, bind variables, bulk insert
- The DataFrame will be written into a SQL Server database
- An Excel report with two charts will be created from data in the SQL Server database
- The report will be read back in

The Excel files are created by `05_sample_data_setup.py` from `data/timesheets/sample.json`.


### StackExchange

- Setup: XML files will be downloaded from archive.org/download/stackexchange
- The files are read line by line, because every row is valid XML on its own
- Data from the XML files will be imported into a SQL Server database
- The same files will be imported into a PostgreSQL database, which needs a different approach
- And into an Oracle database, which needs a third approach again
- Data will be streamed from table to table, in all nine directions between the three systems
- As a bonus, the same data goes into MongoDB, which has no schema to convert against at all

Compared to the PowerShell version, one thing is missing: a bonus section that streams the same data
into an Azure SQL Database, which needs Azure resources rather than a local container, so it is not
part of this demo as it stands.



### Geodata

- Setup: GPX files will be downloaded from berlin.de and michael-mueller-verlag.de, and a GeoJSON file from datahub.io
- The GPX files are read into a DataFrame of type, name and WKT geometry
- WKT is the common currency: no driver here can hand a geometry to a database, so the text goes in and the database builds the geometry in the `VALUES` clause
- The same data goes into SQL Server, PostgreSQL with PostGIS and Oracle Spatial
- Reading a geometry column back gives three different answers on the three systems, and only one of them is an error
- For more than a handful of rows: bulk load the text into a staging table, then convert with one `INSERT ... SELECT`
- As a bonus, GeoJSON goes straight into PostgreSQL and Oracle - SQL Server only speaks WKT

Compared to the PowerShell version this leaves out the "Mauttabelle" bonus, which downloads a German
toll table by scraping a government website for the newest zip file.

### PhotoService

- Setup: the photos are committed to the repository, and a container runs the shop that keeps inventing customers and orders
- Twenty-four JPEGs go into a `bytea` column in PostgreSQL, and on into `VARBINARY(MAX)` in SQL Server
- Binary data needs no conversion code at all - only a smaller `batch_size`, because the rows are megabytes rather than bytes
- Then the harder half: transferring only the rows that are new, while the application keeps writing
- Two queries against a moving source do not see the same database. Name the upper bound, or read both inside one transaction
- An id finds new rows; only a timestamp - or Change Data Capture - finds rows that changed after they were transferred
- This is the scenario that made `lib/` grow `commit=False`, because a transaction in Python belongs to the connection and cannot be passed to a function

Compared to the PowerShell version this leaves out the bonus that streams MongoDB documents into an
Azure SQL Database, which needs Azure. Replaying the application's own events into a target is not
missing — it has a demo of its own, below.

### ProjectStatus

- Setup: one Excel file will be generated from `sample.json`, filled in the way eight project managers would fill in a form
- The rules live in the table: a primary key, three CHECK constraints, a `VARCHAR(50)` and a `DATETIME2`
- `write_sql_table` refuses the whole thing — one statement, one answer, and nothing is imported
- So the rows go in one at a time, and `enable_exception` turns a logged error into something the loop can catch
- Four rows are rejected for four different reasons: a date column with `Late july 2026` in it, a status longer than the column, a colour the constraint does not allow, and `unknown` where a percentage belongs
- The failures are collected with the database's own message and written back out to an Excel file
- Then the loop fixes what can be fixed without guessing — the constraint name comes back in the error, so a bad colour can be retried

This is the scenario where the data is *wrong*, which none of the first four are.

### Event streaming

- Setup: a Redpanda container serves the Kafka API, and the PhotoService application produces an event whenever something happens
- Starts with the outbox you may already have: `order_event`, a table written in the same transaction as the change itself
- Then the same events on a topic, and the three problems a log solves that a table does not: polling, deleting, and a second reader
- The replay loop turns events back into rows — three kinds are inserts, two are updates
- Run the consuming cell twice and the second run sees only what is new, because the offset moved. Nothing had to ask the target what it already had
- Then the part a database comparison cannot do: a reader with a new `group_id` gets the whole history and rebuilds the target from nothing
- Redpanda Console is at `http://127.0.0.1:8080`, there for the same reason pgAdmin is

The same two-minute wait as PhotoService applies, and more strictly: this demo reads the events rather
than the tables, so before the first order there is nothing on the topic but `Added customer`.

## Infrastructure

The repository is designed for and tested on a Windows 11 system with 32 GB of RAM. WSL2 is configured
with Docker to run the databases inside containers. The container setup is taken over from the sibling
repository; only the PhotoService application and its service in the compose file are Python here.

These containers are used: SQL Server 2025, Oracle AI Database 26ai Free, PostgreSQL with
PostGIS, pgAdmin, MongoDB, Redpanda with its console, and one running the PhotoService application.
The exact image versions are pinned in `docker/docker-compose.yaml`, and `VERSIONS.md` lists every
version in the lab, what is newer and what was decided about it.

The PhotoService container is the shop that keeps inventing customers and orders. It is the source of
the data that the PhotoService and event streaming demos move, so both of those need it running — and
it staggers its work over the first two minutes: the first order at 60 seconds, the first payment at
90, the first shipment at 120. Give it that couple of minutes before expecting anything to be there.

Two of the containers have a web interface:

- pgAdmin: http://127.0.0.1:5050/browser/
- Redpanda Console: http://127.0.0.1:8080

All accounts use the same password. As this is a demo environment that only runs locally, the password
is part of the repository. `docker/.env` is where it is configured for the containers themselves, and
`04_docker_compose.sh` reads it from there — but the `CREATE USER` statements in the init SQL still
have it as a literal, so changing `docker/.env` alone is not enough to change it everywhere.


### Sharing one WSL2 installation with the sibling repository

Both repositories are meant to live in the same WSL2 installation. Neither one names a distribution, so
both use the default — install Ubuntu once, then run `01_setup.ps1` in each repository. The second run
finds docker and 7-Zip already there and only does its own half, which for this repository is the ODBC
driver and Python. The volumes belong to the stack rather than to the machine, so each repository
builds its own.

`01_setup.ps1` **sets the machine up, it does not start a demo.** It stops the containers again at the
end, which is what makes running it in both repositories possible: the other setup would otherwise find
these containers holding every port it wants.

To demo, run `start_demo.ps1`. Both repositories publish the same ports, so only one stack can run at a
time, and `start_demo.ps1` stops the other one for you before starting its own — found by the
`com.docker.compose.project` label, so neither repository needs a file from the other. That is a stop
and not a `down`, so the volumes on both sides survive; switching back and forth costs a minute.

Why it stops the other stack rather than letting the ports collide: both repositories use the same
ports, the same password *and* the same database names. A port conflict would at least be loud. Instead
the other stack answers every connection, so a demo started while the sibling is up does not fail — it
succeeds against the wrong volumes.

To see which stack is currently running:

```
wsl --user root docker compose ls
```

**One small thing about switching.** It restarts the PhotoService container, which truncates its tables
and restarts its schedule — so demos 4 and 6 are empty for the first two minutes after every switch, on
whichever side you switch to.


### Install WSL2

I use the Ubuntu 24.04 image by running `wsl --install -d Ubuntu-24.04` in an elevated Command Prompt or
PowerShell on a current Windows 11 system. To start from scratch, you can remove Ubuntu by running
`wsl --unregister Ubuntu-24.04`. At the end of the installation, Ubuntu starts automatically, and you
are prompted to create a Unix user account. The username and password do not matter.


### Clone or download the repository

Open a non-elevated PowerShell and navigate to a folder of your choice. In this guide, I will use
`C:\tmp`.

```
if (-not (Test-Path -Path C:\tmp)) {
    $null = New-Item -Path C:\tmp -ItemType Directory
}
Set-Location -Path C:\tmp
```

If you have git installed, you can just clone the repository:

```
git clone https://github.com/andreasjordan/Python-moves-Data-around.git
```

Or you can download and extract the repository:

```
[Net.WebClient]::new().DownloadFile('https://github.com/andreasjordan/Python-moves-Data-around/archive/refs/heads/main.zip', "$PWD\Python-moves-Data-around.zip")
Expand-Archive -Path $PWD\Python-moves-Data-around.zip -DestinationPath $PWD
Rename-Item -Path $PWD\Python-moves-Data-around-main -NewName Python-moves-Data-around
Remove-Item -Path $PWD\Python-moves-Data-around.zip
```


### Start the installation

To run all setup steps, simply execute `01_setup.ps1` in a non-elevated PowerShell. It shells into WSL2
for most of them, and finishes on the Windows side:

| Step | Runs as | What it does |
| --- | --- | --- |
| `00_check_host.ps1` | you, on Windows | Checks that this machine has Python, the packages, the ODBC driver and a WSL2 distribution, and stops with a list if it has not. Installs nothing. First, because it is the only step that costs nothing when it fails |
| `02_wsl2_setup.sh` | root, in WSL2 | Microsoft ODBC Driver 18, Docker, 7-Zip, and pyenv with Python 3.14.11 |
| `03_python_setup.sh` | you, in WSL2 | `pip install -r requirements.txt` |
| `04_docker_compose.sh` | root, in WSL2 | Waits for the docker daemon, starts the containers, and waits until SQL Server, PostgreSQL, MongoDB and Oracle have created the demo databases |
| `05_sample_data_setup.py` | you, in WSL2 | Creates the Excel files from `sample.json` and downloads the StackExchange and Geodata samples. A download is skipped when its files are already there; `--force` fetches them again |
| `06_test_connections.py` | you, in WSL2 | Opens a connection to every database a demo uses |
| `06_test_connections.py` again | you, on Windows | Waits until Windows can reach the container ports, then runs the same check from the side that runs the demos |
| `docker compose stop` | root, in WSL2 | Stops the containers again. The setup is finished; `start_demo.ps1` is what starts a demo |

Every step announces itself before it runs with the time it started, the slow ones say roughly how
long they take, and each one is closed off with what it actually took — so the timing of a run can be
read off the output afterwards rather than guessed at. `04_docker_compose.sh` is quiet for about two
minutes while it waits for Oracle, and a quiet stretch with no output is hard to tell from a script
that has hung. The times are local, while the container logs are UTC.

The two rows that run on Windows are not an afterthought. The notebooks run on the Windows Python, not
on the one in WSL2, so without them the setup can finish green while a notebook still fails on a
missing package or the missing ODBC driver. And the two runs of `06` do not prove the same thing: the
one in WSL2 reaches the containers over the WSL2 loopback, while the one on Windows goes through the
port forwarding that Windows sets up, which is the only path a notebook ever takes. Those forwards do
not all appear at the same moment, which is why the run on Windows waits for them first — a connection
refused from Windows usually means the forward is not there yet, not that the database is down.

While `06` runs on Windows no `wsl` command is running, so the script holds WSL2 open with a background
`wsl` process until the containers are stopped. Without it WSL2 shuts the distribution down a few
seconds after its last command finishes and takes every container with it, and the connection test
then fails against databases that are no longer running — with a socket error that reads exactly like
the missing port forward above, and is nothing of the kind. If you ever have to tell the two apart, the
container log settles it; note that it is in UTC while the script's output is local time.

A failure in the connection test from Windows does not stop the script before the stop below — the
script reports the failure once the containers are down, and `start_demo.ps1` brings them back in a
minute if you want to look into it.

Python is installed with pyenv, which compiles it from source, so step 2 takes several minutes. It is
installed for your user account and not for root, which is why the later steps do not use `--user root`.
The setup reuses an existing pyenv installation. If it reports `definition not found` for the
requested Python version, run `pyenv update` as your regular user in Ubuntu and rerun the setup.
Use `pyenv versions` to see which interpreter is active. The previous installation remains available.

The whole run takes about seven minutes - measured at 7:51 and 7:09 on two runs into a WSL2 that the
sibling repository had already set up, so docker, 7-Zip and the two large database images were there
and only pyenv, the packages and this repository's own containers were new. Installing this one
first costs the rest of that. The last line of the script reports the total, which is the number to
trust on your machine.

If you are installing both repositories, see
[Sharing one WSL2 installation with the sibling repository](#sharing-one-wsl2-installation-with-the-sibling-repository).


### Switching from MongoDB 7.0 to 8.0

Back up any data you want to keep before starting the updated lab. The first start
uses a new `mongo8` volume for MongoDB 8.0.40. [mongo-init.js](docker/mongo-init.js)
creates the two demo users. The service name `mongo`, port 27017 and connection
settings stay the same. The old `mongo` volume stays on disk. Transfer any custom
collections separately if you need them in the new lab.

To return to the previous data, stop the lab with `docker compose stop` in the
`docker` directory in WSL2. In [docker-compose.yaml](docker/docker-compose.yaml),
change the image back to `mongo:7.0.50`, the mount to `mongo:/data/db` and the
top-level volume declaration to `mongo: {}`. Keep the same Compose project name
and start the demo as usual. This reuses the old data as of the switch. Changes
made on 8.0 stay in `mongo8`. Never start 7.0 against the 8.0 data directory.
Avoid `down -v` when switching versions because it deletes the declared volumes.

### Start the demo

Execute `start_demo.ps1` in a non-elevated PowerShell. It starts the containers, waits until the
databases answer, and then sits in a WSL2 shell. **If you exit that shell, WSL2 shuts down and takes
the containers with it**, so leave the window open for as long as you are demoing.

This keeps all data. It is a start, not a reset — the volumes survive, so every table a demo wrote last
time is still there. One thing to expect in `docker compose logs sqlserver` afterwards: its init script
runs on every start and its `CREATE LOGIN` / `CREATE DATABASE` statements are unconditional, so the log
fills with "already exists" errors. They are harmless and the databases are fine.

Run this after a reboot too, and whenever you are switching back from the sibling repository — it stops
that repository's containers first, because both publish the same ports.


### Reset the containers

A demo leaves data behind, and the next run of the same demo may not like it. There are two levels of
reset, and the cheap one is usually the one you want.

Both commands below are run from the repository directory, and both need the containers to be up —
they talk to the docker daemon inside WSL2. If WSL2 has been shut down, run `start_demo.ps1` first,
because that is what starts the daemon.

**Just the PhotoService application.** This is what demos 4 and 6 need, and it costs seconds:

```
wsl --cd "$PWD\docker" --user root docker compose restart photoservice
```

The application truncates its own PostgreSQL tables, drops its MongoDB collection and empties the Kafka
topic when it starts, so this puts it back to nothing. It also restarts the clock: the first order is
scheduled 60 seconds later, the first payment at 90, the first shipment at 120. **Give it those two
minutes before expecting demos 4 and 6 to be interesting** — inside that window the tables and the
topic are nearly empty, which looks broken and is not.

Note what this does *not* touch: the SQL Server tables those demos transfer data *into*. Those are the
demo's own output, and the notebooks clean up after themselves.

**Everything, back to how the setup left it:**

```
wsl --cd "$PWD\docker" --user root docker compose down -v
.\start_demo.ps1
```

`-v` is the whole point — it removes the named volumes, and that is what actually deletes the data.
Without it you get the restart described above. With it, every container starts empty and re-runs its
init scripts, so all five scenario databases are created again exactly as the setup made them.

**It costs about two minutes**, because the Oracle image ships a prebuilt database rather than creating
one on first start, and it does not re-download the images. Use it whenever you want a genuinely clean
lab — the only thing it costs you is whatever you had not saved.

It is also the only way to pick up a change to the init SQL under `docker/`, because those scripts run
only when a volume is created.

**If you installed the lab while it still ran Oracle Express Edition 21c:** the first `start_demo.ps1`
after the update creates a new Oracle volume and leaves the old one where it is, and `down -v` does not
remove it either, because the compose file no longer names it. It is about 11 GB that nothing uses:

```
wsl --user root docker volume rm python-moves-data-around_oracle
```


### When something cannot connect

Execute `07_check_ports.ps1` in a second PowerShell window, while the other one sits in its WSL2
shell. For every published port it says whether Windows has a listener for it and whether a connection
gets through:

```
1433   SQL Server         CONNECT   listener on ::1 (wslrelay)
1521   Oracle             CONNECT   listener on ::1 (wslrelay)
...
```

`NO LISTENER` means Windows has not published that container port yet. The database is very probably
running and answering fine inside WSL2 — the forward is what is missing, and the usual answer is to
wait a little. This is worth knowing because a driver reports it as an error about the *database*: the
Oracle driver says `DPY-6005: cannot connect to database`, which sounds like Oracle refused, when in
fact nothing was listening on this side to refuse.

If every port connects and a demo still cannot reach a database, the network is not the problem — run
`06_test_connections.py`, which asks the drivers rather than the sockets.
