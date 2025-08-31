from flask import Flask, render_template, jsonify, request
from time import perf_counter
from config import tasks_col, machines_col, meta_col
from solver import solve_fjsp

app = Flask(__name__)

ORDER_TO_TYPE = {
    1: "Cutting",   # Kesme
    2: "Carving",   # Oyma
    3: "Splitting", # Bükme
    4: "Facing"     # Yanak Açma
}

def save_solve_stats(makespan, duration_ms):
    meta_col.update_one(
        {"_id": "last_solve"},
        {"$set": {
            "makespan_min": makespan if makespan is not None else None,
            "duration_ms": int(duration_ms),
        }},
        upsert=True
    )

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/stats")
def stats():
    machines = list(machines_col.find({}, {"_id": 0}))
    tasks = list(tasks_col.find({}, {"_id": 0}))

    m_count = len(machines)
    t_count = len(tasks)

    last = meta_col.find_one({"_id": "last_solve"}) or {}
    makespan_min = last.get("makespan_min")
    duration_ms  = last.get("duration_ms")

    if makespan_min is None and tasks:
        min_start = min([t.get("start_time", 0) for t in tasks if "start_time" in t], default=0)
        max_end   = max([t.get("end_time", 0)   for t in tasks if "end_time"   in t], default=0)
        if max_end > min_start:
            makespan_min = max_end - min_start

    return jsonify({
        "machines_count": m_count,
        "tasks_count": t_count,
        "makespan_min": makespan_min,
        "solve_duration_ms": duration_ms
    })

@app.route("/gantt")
def gantt_custom():
    return render_template("gantt_custom.html")

@app.route("/gantt-data")
def gantt_data():
    machines = list(machines_col.find({}, {"_id": 0}))
    tasks = list(tasks_col.find({}, {"_id": 0}))

    type_order = {"Cutting": 1, "Carving": 2, "Splitting": 3, "Facing": 4}
    machines.sort(key=lambda m: (type_order.get(m["type"], 99), m["machine_id"]))

    machine_list = [{"id": m["machine_id"], "name": f"{m['type']} {m['machine_id']}", "type": m["type"]} for m in machines]

    task_list = []
    for t in tasks:
        if "start_time" in t and "end_time" in t:
            task_list.append({
                "id": t["id"],
                "job_id": t["job_id"],
                "machine_id": t["machine_id"],
                "start": t["start_time"],
                "end": t["end_time"]
            })

    return jsonify({"machines": machine_list, "tasks": task_list})

def _get_task(task_id: int):
    t = tasks_col.find_one({"id": task_id})
    if not t:
        raise ValueError("Task not found")
    if "order_task" not in t and "ordertask" in t:
        t["order_task"] = t["ordertask"]
    if "duration_minute" not in t and "durationminute" in t:
        t["duration_minute"] = t["durationminute"]
    if "dependency_task_id" not in t and "dependencytaskid" in t:
        t["dependency_task_id"] = t["dependencytaskid"]
    return t

def _machine_type(machine_id: int):
    m = machines_col.find_one({"machine_id": machine_id})
    return m["type"] if m else None

@app.route("/update-task", methods=["POST"])
def update_task():
    data = request.json or {}
    try:
        task_id    = int(data["id"])
        new_start  = int(data["start_time"])
        duration   = int(data["duration"])
        new_end    = new_start + duration
        new_mid    = int(data["machine_id"])
    except Exception:
        return jsonify({"ok": False, "reason": "Bad payload"}), 400

    try:
        task = _get_task(task_id)
    except ValueError:
        return jsonify({"ok": False, "reason": "Task not found"}), 400

    required_type = ORDER_TO_TYPE.get(int(task.get("order_task", 0)))
    target_type   = _machine_type(new_mid)
    if required_type is None or target_type is None:
        return jsonify({"ok": False, "reason": "Unknown task/machine type"}), 400
    if target_type != required_type:
        return jsonify({"ok": False, "reason": f"Bu görev sadece {required_type} makinelerinde çalışır"}), 400

    pred_id = task.get("dependency_task_id")
    if pred_id:
        pred = _get_task(int(pred_id))
        pred_end = pred.get("end_time")
        if pred_end is None:
            pred_start = pred.get("start_time", 0)
            pred_end = pred_start + int(pred.get("duration_minute", 0))
        if new_start < pred_end:
            return jsonify({"ok": False, "reason": "Önceki görev (dependency) bitmeden başlayamaz"}), 400

    succ = tasks_col.find_one({"dependency_task_id": task_id})
    if succ:
        succ_start = succ.get("start_time")
        if succ_start is not None and new_end > succ_start:
            return jsonify({"ok": False, "reason": "Sonraki görev başlangıcını aşamaz"}), 400

    # Geçerli → önce DB'de task güncelle
    tasks_col.update_one(
        {"id": task_id},
        {"$set": {
            "start_time": new_start,
            "end_time": new_end,
            "machine_id": new_mid
        }}
    )

    all_tasks    = list(tasks_col.find({}, {"_id": 0}))
    all_machines = list(machines_col.find({}, {"_id": 0}))

    t0 = perf_counter()
    result = solve_fjsp(all_tasks, all_machines)
    t1 = perf_counter()
    solve_ms = (t1 - t0) * 1000

    if result["status"] not in ("OPTIMAL", "FEASIBLE"):
        tasks_col.update_one({"id": task_id},
                             {"$set": {"start_time": task.get("start_time"),
                                       "end_time": task.get("end_time"),
                                       "machine_id": task.get("machine_id")}})
        return jsonify({"ok": False, "reason": "Solver feasible çözüm üretemedi, değişiklik geri alındı"}), 400

    for r in result["solution"]:
        tasks_col.update_one(
            {"id": r["task_id"]},
            {"$set": {"start_time": r["start_time"], "end_time": r["end_time"]}}
        )

    save_solve_stats(result.get("makespan"), solve_ms)

    return jsonify({"ok": True, "makespan": result.get("makespan"), "solve_duration_ms": int(solve_ms), "solution": result["solution"]})

@app.route("/solve", methods=["GET", "POST"])
def solve_schedule():
    tasks = list(tasks_col.find({}, {"_id": 0}))
    machines = list(machines_col.find({}, {"_id": 0}))

    t0 = perf_counter()
    result = solve_fjsp(tasks, machines)
    t1 = perf_counter()
    solve_ms = (t1 - t0) * 1000

    if result["status"] in ("OPTIMAL", "FEASIBLE"):
        for r in result["solution"]:
            tasks_col.update_one(
                {"id": r["task_id"]},
                {"$set": {"start_time": r["start_time"], "end_time": r["end_time"]}}
            )
        save_solve_stats(result.get("makespan"), solve_ms)

    return jsonify(result)

if __name__ == "__main__":
    app.run(debug=True, port=5000)

