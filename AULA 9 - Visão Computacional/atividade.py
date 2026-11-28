from collections import Counter
import os

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"

import cv2
import numpy as np
import torch
from ultralytics import YOLO

torch.set_num_threads(1)

MODEL_PATH = "yolo11n.pt"
_model = None


def get_model() -> YOLO:
    global _model
    if _model is None:
        _model = YOLO(MODEL_PATH)
    return _model


def resize_max_side(image, max_side: int = 800):
    h, w = image.shape[:2]
    maior = max(h, w)
    if maior <= max_side:
        return image
    scale = max_side / maior
    return cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def resumir_deteccoes(encontrados: list[dict]) -> dict:
    contagem_por_label = Counter(item["label"] for item in encontrados)
    return {
        "total_objetos": len(encontrados),
        "total_pessoas": contagem_por_label.get("person", 0),
        "por_classe": dict(contagem_por_label),
    }


def encontrar_pontos_atencao(img, encontrados: list[dict], max_pontos: int = 3) -> list[dict]:
    h, w = img.shape[:2]
    pontos = []

    # 1. Prioriza objetos detectados com peso por confiança e tamanho da caixa
    ranqueados = sorted(
        encontrados,
        key=lambda item: item["confidence"]
        * (((item["bbox"][2] - item["bbox"][0]) * (item["bbox"][3] - item["bbox"][1])) / max(w * h, 1)),
        reverse=True,
    )

    for item in ranqueados:
        x1, y1, x2, y2 = item["bbox"]
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        pontos.append({
            "origem": f"objeto ({item['label']})",
            "centro": [cx, cy],
            "motivo": f"destaque de {item['label']} (conf. {item['confidence']:.2f})",
        })
        if len(pontos) >= max_pontos:
            return pontos

    # 2. Se faltarem pontos, busca regiões de alto contraste/detalhe via OpenCV
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (21, 21), 0)
    destaque = cv2.absdiff(gray, blur)
    destaque = cv2.GaussianBlur(destaque, (31, 31), 0)

    for _ in range(max_pontos - len(pontos)):
        _, max_val, _, max_loc = cv2.minMaxLoc(destaque)
        if max_val <= 0:
            break
        cx, cy = int(max_loc[0]), int(max_loc[1])
        pontos.append({
            "origem": "contraste_visual",
            "centro": [cx, cy],
            "motivo": "regiao com maior contraste e detalhe visual",
        })
        cv2.circle(destaque, (cx, cy), 45, 0, -1)

    return pontos


def gerar_divulgacao(
    resumo: dict,
    pontos_atencao: list[dict],
    marca_ou_lugar: str = "nosso espaço",
    objetivo: str = "divulgar",
) -> str:
    pessoas = resumo["total_pessoas"]
    por_classe = resumo["por_classe"]
    foco = pontos_atencao[0]["motivo"] if pontos_atencao else "composicao visual da cena"

    if pessoas > 0:
        cena_txt = f"com {pessoas} pessoa(s) vivendo a experiencia"
    elif por_classe:
        itens_txt = ", ".join(f"{qtd} {cls}" for cls, qtd in por_classe.items())
        cena_txt = f"destacando {itens_txt}"
    else:
        cena_txt = "com visual limpo e convidativo"

    acao = "Conheca e aproveite" if objetivo.lower() == "vender" else "Venha descobrir"
    return (
        f"[{objetivo.upper()}] {marca_ou_lugar}: cena {cena_txt}, "
        f"com ponto focal em {foco}. {acao} {marca_ou_lugar} e veja de perto!"
    )


def analisar_imagem(
    image_path: str,
    marca_ou_lugar: str = "Espaco Criativo",
    objetivo: str = "divulgar",
    alvos: set[str] | None = None,
    conf_min: float = 0.4,
    imgsz: int = 512,
    output_path: str | None = "saida.jpg",
) -> dict:
    img = cv2.imread(image_path)
    if img is None:
        raise ValueError(f"Imagem inválida ou não encontrada: {image_path}")

    img = resize_max_side(img, max_side=800)
    model = get_model()

    results = model.predict(
        source=img,
        imgsz=imgsz,
        conf=conf_min,
        device="cpu",
        verbose=False,
    )

    nomes = model.names
    alvos_norm = {a.strip().lower() for a in alvos} if alvos else None
    encontrados = []

    for box in results[0].boxes:
        cls_id = int(box.cls[0].item())
        label = nomes[cls_id].lower()
        if alvos_norm and label not in alvos_norm:
            continue

        x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
        conf = round(float(box.conf[0].item()), 3)
        encontrados.append({"label": label, "confidence": conf, "bbox": [x1, y1, x2, y2]})

        if output_path:
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 200, 0), 2)
            cv2.putText(
                img,
                f"{label} {conf:.2f}",
                (x1, max(y1 - 6, 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 200, 0),
                2,
            )

    resumo = resumir_deteccoes(encontrados)
    pontos_atencao = encontrar_pontos_atencao(img, encontrados, max_pontos=3)
    texto_campanha = gerar_divulgacao(resumo, pontos_atencao, marca_ou_lugar, objetivo)

    if output_path:
        for idx, pt in enumerate(pontos_atencao, start=1):
            cx, cy = pt["centro"]
            cv2.circle(img, (cx, cy), 14, (0, 165, 255), 2)
            cv2.putText(
                img,
                f"Foco {idx}",
                (cx + 10, max(cy - 10, 14)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 165, 255),
                2,
            )
        cv2.imwrite(output_path, img)

    return {
        "objetos": encontrados,
        "resumo": resumo,
        "pontos_atencao": pontos_atencao,
        "texto_campanha": texto_campanha,
    }


if __name__ == "__main__":
    resultado = analisar_imagem(
        image_path="campanha.png",
        marca_ou_lugar="Cafe Aurora",
        objetivo="vender",  # troque para "divulgar" se preferir
        alvos={"person", "car", "dog", "cat", "bird", "fire hydrant"},
        conf_min=0.4,
        imgsz=512,
        output_path="saida.jpg",
    )

    print("Objetos detectados:", resultado["objetos"])
    print(f"Total de objetos: {resultado['resumo']['total_objetos']}")
    print(f"Total de pessoas: {resultado['resumo']['total_pessoas']}")
    print(f"Detalhamento por classe: {resultado['resumo']['por_classe']}")
    print("Pontos de atencao:", resultado["pontos_atencao"])
    print("Sugestao de divulgar/vender:", resultado["texto_campanha"])