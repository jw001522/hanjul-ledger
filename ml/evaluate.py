"""Evaluate the fixed synthetic split; never tune using the test labels."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import csv
import json
from sklearn.metrics import accuracy_score,f1_score,confusion_matrix
from classifier import base_model
from domain import CATEGORIES

root=Path(__file__).resolve().parents[1]
with(root/'data/expenses.csv').open(encoding='utf-8-sig')as file:rows=[r for r in csv.DictReader(file)if r['split']=='test']
vectorizer,model=base_model();expected=[r['category']for r in rows];predicted=model.predict(vectorizer.transform([r['text']for r in rows]))
result={'test_count':len(rows),'correct':sum(a==b for a,b in zip(expected,predicted)),
    'accuracy':float(accuracy_score(expected,predicted)),'macro_f1':float(f1_score(expected,predicted,average='macro')),
    'categories':CATEGORIES,'confusion_matrix':confusion_matrix(expected,predicted,labels=CATEGORIES).tolist(),
    'note':'AI-assisted synthetic examples; shared vocabulary; not a real-user accuracy estimate.'}
print(json.dumps(result,ensure_ascii=True,indent=2))
