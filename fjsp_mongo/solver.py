from ortools.sat.python import cp_model

def solve_fjsp(tasks, machines):
    model = cp_model.CpModel()

    horizon = sum(t["duration_minute"] for t in tasks)

    task_starts = {}
    task_ends = {}
    task_intervals = {}

    for t in tasks:
        start = model.NewIntVar(0, horizon, f"start_{t['id']}")
        end = model.NewIntVar(0, horizon, f"end_{t['id']}")
        interval = model.NewIntervalVar(start, t["duration_minute"], end, f"interval_{t['id']}")

        task_starts[t["id"]] = start
        task_ends[t["id"]] = end
        task_intervals[t["id"]] = interval

    # Makine kısıtları (aynı anda bir görev)
    machine_to_tasks = {}
    for t in tasks:
        machine_to_tasks.setdefault(t["machine_id"], []).append(t["id"])

    for machine_id, t_ids in machine_to_tasks.items():
        model.AddNoOverlap([task_intervals[t_id] for t_id in t_ids])

    for t in tasks:
        if t["dependency_task_id"]:
            model.Add(task_starts[t["id"]] >= task_ends[t["dependency_task_id"]])

    makespan = model.NewIntVar(0, horizon, "makespan")
    model.AddMaxEquality(makespan, [task_ends[t["id"]] for t in tasks])
    model.Minimize(makespan)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 60
    status = solver.Solve(model)

    solution = []
    if status in [cp_model.OPTIMAL, cp_model.FEASIBLE]:
        for t in tasks:
            solution.append({
                "task_id": t["id"],
                "job_id": t["job_id"],
                "machine_id": t["machine_id"],
                "start_time": solver.Value(task_starts[t["id"]]),
                "end_time": solver.Value(task_ends[t["id"]])
            })

    return {
        "status": solver.StatusName(status),
        "makespan": solver.ObjectiveValue() if status != cp_model.INFEASIBLE else None,
        "solution": solution
    }
