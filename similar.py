"""Local Chroma search over labeled examples and explicitly remembered corrections."""
import csv
from hashlib import sha256
from pathlib import Path
from threading import Lock

import chromadb
from chromadb.config import Settings
from sklearn.feature_extraction.text import HashingVectorizer

from domain import normalize


class SimilarExpenses:
    def __init__(self, directory, dataset=None):
        dataset = dataset or Path(__file__).parent / "data" / "expenses.csv"
        self.vectorizer = HashingVectorizer(
            analyzer="char", ngram_range=(2, 4), n_features=1024,
            alternate_sign=False, preprocessor=normalize, lowercase=False,
        )
        self.client = chromadb.PersistentClient(
            path=str(directory), settings=Settings(anonymized_telemetry=False)
        )
        version = sha256(dataset.read_bytes()).hexdigest()[:12]
        self.examples = self.collection(f"expenses-char24-v1-{version}")
        self.corrections = self.collection("corrections-char24-v1")
        self.lock = Lock()
        self.indexed_feedback = None
        if not self.examples.count():
            with dataset.open(encoding="utf-8-sig") as source:
                rows = [
                    row for row in csv.DictReader(source)
                    if row["split"] == "train" and not row["text"].endswith(" 결제했어요")
                ]
            self.index(
                self.examples,
                [f"example-{number}" for number in range(len(rows))],
                [row["text"] for row in rows],
                [row["category"] for row in rows],
            )

    def collection(self, name):
        return self.client.get_or_create_collection(
            name, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
        )

    def index(self, collection, identifiers, descriptions, categories):
        vectors = self.vectorizer.transform(descriptions)
        for start in range(0, len(identifiers), 500):
            batch = slice(start, start + 500)
            collection.upsert(
                ids=identifiers[batch], documents=descriptions[batch],
                embeddings=vectors[batch].toarray().tolist(),
                metadatas=[{"category": category} for category in categories[batch]],
            )

    def refresh_corrections(self, feedback):
        snapshot = tuple((row["text"], row["category"]) for row in feedback)
        if snapshot == self.indexed_feedback:
            return
        identifiers = [sha256(normalize(value).encode()).hexdigest() for value, _ in snapshot]
        if snapshot:
            self.index(self.corrections, identifiers, [value for value, _ in snapshot],
                       [category for _, category in snapshot])
        obsolete = sorted(set(self.corrections.get(include=[])["ids"]) - set(identifiers))
        for start in range(0, len(obsolete), 500):
            self.corrections.delete(ids=obsolete[start:start + 500])
        self.indexed_feedback = snapshot

    def find(self, description, read_feedback=None):
        vector = self.vectorizer.transform([description])
        if not vector.nnz:
            return []
        embedding = vector.toarray().tolist()
        with self.lock:
            sources = [(self.examples, "학습 예시")]
            if read_feedback is not None:
                self.refresh_corrections(read_feedback())
                sources.insert(0, (self.corrections, "내가 확인한 분류"))
            candidates = []
            for collection, source in sources:
                count = collection.count()
                if not count:
                    continue
                results = collection.query(query_embeddings=embedding, n_results=min(12, count))
                for example, label, distance in zip(
                    results["documents"][0], results["metadatas"][0], results["distances"][0]
                ):
                    if distance <= 0.72:
                        candidates.append((distance, example, label["category"], source))
        examples = []
        seen = set()
        for _, example, category, source in sorted(
            candidates, key=lambda row: (round(row[0], 5), row[3] == "학습 예시")
        ):
            key = normalize(example)
            if key not in seen:
                examples.append(dict(text=example, category=category, source=source))
                seen.add(key)
            if len(examples) == 3:
                break
        return examples
