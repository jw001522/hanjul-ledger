"""Real sklearn supervised classification, trained once per Python process."""
import copy
import csv
from functools import lru_cache
from pathlib import Path
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.naive_bayes import MultinomialNB
from domain import normalize

@lru_cache(maxsize=1)
def base_model():
    with (Path(__file__).parent/'data/expenses.csv').open(encoding='utf-8-sig') as file:
        rows=[r for r in csv.DictReader(file) if r['split']=='train']
    vectorizer=CountVectorizer(analyzer='char',ngram_range=(1,3),preprocessor=normalize,lowercase=False)
    matrix=vectorizer.fit_transform([r['text']for r in rows])
    model=MultinomialNB(alpha=1.0).fit(matrix,[r['category']for r in rows])
    return vectorizer,model

def predict(text,feedback=()):
    vectorizer,base=base_model()
    model=copy.deepcopy(base)
    if feedback:
        model.partial_fit(vectorizer.transform([f['text']for f in feedback]),[f['category']for f in feedback],sample_weight=[3.0]*len(feedback))
    scores=model.predict_proba(vectorizer.transform([text]))[0]
    ranked=sorted(zip(model.classes_,scores),key=lambda p:p[1],reverse=True)
    norm=normalize(text)
    remembered=next((f['category']for f in reversed(feedback)if normalize(f['text'])==norm),None)
    bigrams=[norm[i:i+2]for i in range(len(norm)-1)if ' ' not in norm[i:i+2]]
    coverage=sum(x in vectorizer.vocabulary_ for x in bigrams)/max(len(bigrams),1)
    generic=norm in ['마트','편의점','쿠팡','다이소','네이버페이','카카오페이','결제','온라인결제']
    return {'category':remembered or str(ranked[0][0]),'remembered':bool(remembered),
        'review':not remembered and (coverage<.35 or ranked[0][1]<.6 or ranked[0][1]-ranked[1][1]<.15 or generic),
        'ranked':[(str(c),float(p))for c,p in ranked]}
