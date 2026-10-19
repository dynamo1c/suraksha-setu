"""Give the simulated Michaung citizens skills and "willing to volunteer", so the shelter workforce
screens have real candidates in the demo (re-runnable: replaces the simulated people's skills only).

    python scripts/seed_skills.py            # ~35 % of simulated adults get a skill, ~50 % volunteer
"""
import os
import random
import subprocess
import sys

DOCKER = os.environ.get("DOCKER", r"C:\Users\Yoooo!\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe")
# rough mix of a Chennai neighbourhood; fishers / boat owners matter for the rescue side too
SKILLS = (["labour"] * 10 + ["cook"] * 8 + ["driver"] * 6 + ["teacher"] * 4 + ["electrician"] * 3 + ["plumber"] * 3 +
          ["first_aid"] * 4 + ["nurse"] * 2 + ["doctor"] * 1 + ["pharmacist"] * 1 + ["security"] * 2 + ["ex_service"] * 1 +
          ["fisher"] * 3 + ["boat"] * 1 + ["swimmer"] * 3 + ["childcare"] * 2 + ["ncc_nss"] * 2 + ["counsellor"] * 1 +
          ["carpenter"] * 2 + ["translator"] * 1)


def sql(q: str) -> str:
    r = subprocess.run([DOCKER, "exec", "-i", "suraksha-setu-db-1", "psql", "-U", "suraksha", "-d", "suraksha", "-tAc", q],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    return r.stdout.strip()


def main() -> None:
    rnd = random.Random(2023)
    ids = [int(x) for x in sql("select id from citizens where name like 'Sim %' and (age is null or age >= 18) order by id").split()]
    if not ids:
        sys.exit("no simulated citizens (run scripts/simulate.py first)")
    sql(f"delete from citizen_skills where citizen_id in (select id from citizens where name like 'Sim %')")
    sql("update citizens set volunteer = false where name like 'Sim %'")
    rows, vols = [], []
    for cid in ids:
        if rnd.random() < 0.35:
            picks = {rnd.choice(SKILLS)}
            if rnd.random() < 0.15:
                picks.add(rnd.choice(SKILLS))
            rows += [f"({cid}, '{s}')" for s in picks]
        if rnd.random() < 0.5:
            vols.append(str(cid))
    if rows:
        sql("insert into citizen_skills (citizen_id, skill) values " + ",".join(rows))
    if vols:
        sql(f"update citizens set volunteer = true where id in ({','.join(vols)})")
    print(f"{len(ids)} simulated adults: {len(rows)} skills given, {len(vols)} willing to volunteer")


if __name__ == "__main__":
    main()
