"""从 rxn-insight 0.1.3 utils.py 中摘出的 curate_smirks（MIT）。"""
import pandas as pd


def curate_smirks(df: pd.DataFrame) -> pd.DataFrame:
    """校正 SMIRKS 库：丢掉 RDKit 解析不了的条目，并统计反应物/产物个数。"""
    from rdkit.Chem import AllChem

    valid = []
    for i in df.index:
        try:
            rxn = AllChem.ReactionFromSmarts(df["smirks"][i])
            if rxn is not None:
                valid.append(i)
        except Exception:
            pass

    n_dropped = len(df) - len(valid)
    if n_dropped > 0:
        import warnings

        warnings.warn(
            f"Dropped {n_dropped} SMIRKS entries that RDKit could not parse.",
            stacklevel=2,
        )
        df = df.loc[valid].reset_index(drop=True)

    df["nreact"] = 0
    df["nproduct"] = 0
    for i in df.index:
        reactants = df["smirks"][i].split(">>")[0]
        df.loc[i, "nreact"] = len(reactants.split("."))
        products = df["smirks"][i].split(">>")[1]
        df.loc[i, "nproduct"] = len(products.split("."))
    return df
