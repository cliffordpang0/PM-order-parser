"""Run the three requested model alternatives on dev only, sequentially."""
import os
import subprocess
import sys
from datetime import datetime, timezone
from parser import ROOT, load_json, request_json, write_json
from benchmark_jobs import LOCK, PROGRESS, benchmark_running

MODELS = ('qwen3.5:9b', 'llama3.1:8b', 'gemma3:12b')
BASE = 'http://127.0.0.1:11434'

def now():
    return datetime.now(timezone.utc).isoformat()

def unload(model):
    try:
        request_json(BASE, '/api/generate', {'model': model, 'keep_alive': 0}, timeout=15)
    except (OSError, ValueError):
        pass

def main():
    if benchmark_running():
        raise RuntimeError('A benchmark suite is already running')
    if LOCK.exists():
        LOCK.unlink()
    with LOCK.open('x', encoding='utf-8') as f:
        import json
        json.dump({'pid':os.getpid(),'started_at':now()},f)
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S')
    count=len(load_json(ROOT/'data/splits.json')['dev'])
    plan={'started_at':now(),'status':'running','split':'dev','cases_per_run':count,'runs':[]}
    for model in MODELS:
        for mode in ('schema','unconstrained'):
            plan['runs'].append({'model':model,'mode':mode,'name':f'dev-{model.replace(":","-")}-{mode}-{stamp}',
                                 'status':'queued','total':count})
    write_json(PROGRESS,plan)
    try:
        for run in plan['runs']:
            run.update(status='running',started_at=now())
            write_json(PROGRESS,plan)
            out=ROOT/'runs'/run['name']
            print('START '+run['model']+' '+run['mode'],flush=True)
            try:
                subprocess.run([sys.executable,str(ROOT/'parser.py'),'run','--model',run['model'],
                    '--base-url',BASE,'--mode',run['mode'],'--split','dev','--out',str(out)],cwd=ROOT,check=True)
                subprocess.run([sys.executable,str(ROOT/'parser.py'),'score','--run',str(out)],cwd=ROOT,check=True,stdout=subprocess.PIPE,text=True)
                report=load_json(out/'report.json')
                run.update(status='complete',summary=report['summary'],finished_at=now())
                print('SCORED '+run['model']+' '+run['mode']+' '+str(report['summary']['exact_match'])+'/'+str(count),flush=True)
            except (OSError,subprocess.CalledProcessError,ValueError) as exc:
                run.update(status='failed',error=str(exc),finished_at=now())
                print('FAILED '+run['model']+' '+run['mode']+': '+str(exc),flush=True)
            write_json(PROGRESS,plan)
            unload(run['model'])
        plan['status']='complete' if all(r['status']=='complete' for r in plan['runs']) else 'completed_with_errors'
        plan['finished_at']=now()
        write_json(PROGRESS,plan)
    except BaseException:
        plan['status']='interrupted'
        plan['finished_at']=now()
        write_json(PROGRESS,plan)
        raise
    finally:
        if LOCK.exists() and load_json(LOCK).get('pid')==os.getpid():
            LOCK.unlink()

if __name__=='__main__':
    main()
