from flask import Flask, render_template, request, jsonify
import pandas as pd
import json
import math

app = Flask(__name__)

# Load fodder dataset
fodder_df = pd.read_excel("Fodder and Nutrients.xlsx")
fodder_df = fodder_df[["Ingredient", "CP", "ME"]]

# Requirement Dictionary (ME, CP)
REQ = {
    "Calves (0–3 mo)": (4.0, 350),
    "Growing Calves (3–12 mo)": (6.5, 500),
    "Heifers (12–24 mo)": (9.0, 700),
    "Pregnant Heifers (24–30 mo)": (11.0, 900),
    "Dry Cows": (12.0, 900),
    "Lactating Cows – Early": (24.0, 1800),
    "Lactating Cows – Mid": (20.0, 1500),
    "Lactating Cows – Late": (16.0, 1200),
    "Adult Bulls": (15.0, 1200),
}

# Weighted Intake Capacities (DMI multipliers)
DMI = {
    "Calves (0–3 mo)": 0.5,
    "Growing Calves (3–12 mo)": 1.0,
    "Heifers (12–24 mo)": 1.5,
    "Pregnant Heifers (24–30 mo)": 2.0,
    "Dry Cows": 3.0,
    "Lactating Cows – Early": 4.0,
    "Lactating Cows – Mid": 3.8,
    "Lactating Cows – Late": 3.5,
    "Adult Bulls": 3.0,
}

# Reference nutrient densities for specific suggestions
ME_sources = {
    "Maize": 3.1,
    "Barley": 2.9,
}

CP_sources = {
    "Soybean Meal": 440,
    "Groundnut Cake": 450,
}

def safe_round(value, decimals=2):
    """Safely round a value, returning 0 if NaN or infinite"""
    if value is None or math.isnan(value) or math.isinf(value):
        return 0
    return round(value, decimals)

def status(sup, req):
    if req == 0:
        return "–"
    low = req * 0.9
    high = req * 1.1
    if sup < low:
        return "Lacking"
    elif sup > high:
        return "Excessive"
    else:
        return "Adequate"

@app.route('/')
def index():
    fodders_list = fodder_df.to_dict('records')
    groups = list(REQ.keys())
    return render_template('index.html', fodders=fodders_list, groups=groups, dmi=DMI)

@app.route('/search_fodders', methods=['GET'])
def search_fodders():
    search = request.args.get('q', '').lower()
    fodders = fodder_df["Ingredient"].tolist()
    
    if search:
        filtered = [f for f in fodders if search in f.lower()]
        return jsonify(filtered[:30])
    
    return jsonify(fodders[:30])

@app.route('/get_fodder_info', methods=['POST'])
def get_fodder_info():
    data = request.json
    fodder_name = data.get('fodder')
    
    row = fodder_df[fodder_df["Ingredient"] == fodder_name]
    if not row.empty:
        row = row.iloc[0]
        return jsonify({
            'ingredient': fodder_name,
            'cp': float(row['CP']),
            'me': float(row['ME'])
        })
    
    return jsonify({'error': 'Fodder not found'}), 404

@app.route('/calculate', methods=['POST'])
def calculate():
    data = request.json
    counts = data.get('counts', {})
    feeds = data.get('feeds', {})
    
    # Calculate total ME and CP supplied
    total_ME = 0.0
    total_CP = 0.0
    
    for fodder, amount in feeds.items():
        row = fodder_df[fodder_df["Ingredient"] == fodder]
        if not row.empty:
            row = row.iloc[0]
            total_ME += float(row["ME"]) * float(amount)
            total_CP += float(row["CP"]) * 10 * float(amount)
    
    # Calculate DMI weights
    groups = list(REQ.keys())
    group_weights = {g: counts.get(g, 0) * DMI[g] for g in groups}
    total_DMI_weight = sum(group_weights.values())
    
    # If no animals, return early with zeros
    if total_DMI_weight == 0:
        return jsonify({
            "total_me": safe_round(total_ME),
            "total_cp": safe_round(total_CP, 0),
            "evaluation": [],
            "recommendations": []
        })
    
    # Allocate ME/CP internally
    group_supplied = {}
    for g in groups:
        proportion = group_weights[g] / total_DMI_weight
        ME_sup = total_ME * proportion
        CP_sup = total_CP * proportion
        group_supplied[g] = (ME_sup, CP_sup)
    
    # Evaluate each group
    evaluated = []
    recommendations = []
    
    for g in groups:
        n = counts.get(g, 0)
        if n == 0:
            continue
            
        me_req = REQ[g][0] * n
        cp_req = REQ[g][1] * n
        me_sup, cp_sup = group_supplied[g]
        
        evaluated.append({
            "group": g,
            "me_required": safe_round(me_req),
            "me_supplied": safe_round(me_sup),
            "me_status": status(me_sup, me_req),
            "cp_required": safe_round(cp_req),
            "cp_supplied": safe_round(cp_sup),
            "cp_status": status(cp_sup, cp_req),
        })
        
        # Generate recommendations
        me_gap = me_sup - me_req
        cp_gap = cp_sup - cp_req
        
        rec_text = []
        
        # ME Recommendation
        if me_gap < -0.5:
            deficit = abs(me_gap)
            rec_text.append(f"⚡ ME deficit: {deficit:.1f} Mcal")
            rec_text.append("→ Add:")
            for feed, me_val in ME_sources.items():
                kg_required = deficit / me_val
                rec_text.append(f"  - {kg_required:.2f} kg {feed}")
        elif me_gap > 0.5:
            excess = me_gap
            rec_text.append(f"⚠️ ME excess: {excess:.1f} Mcal")
            rec_text.append("→ Reduce:")
            for feed, me_val in ME_sources.items():
                kg_reduce = excess / me_val
                rec_text.append(f"  - {kg_reduce:.2f} kg {feed}")
        else:
            rec_text.append("✅ Energy supply adequate")
        
        # CP Recommendation
        if cp_gap < -50:
            deficit = abs(cp_gap)
            rec_text.append(f"🥜 CP deficit: {deficit:.0f} g")
            rec_text.append("→ Add:")
            for feed, cp_val in CP_sources.items():
                kg_required = deficit / cp_val
                rec_text.append(f"  - {kg_required:.2f} kg {feed}")
        elif cp_gap > 50:
            excess = cp_gap
            rec_text.append(f"⚠️ CP excess: {excess:.0f} g")
            rec_text.append("→ Reduce protein cakes")
        else:
            rec_text.append("✅ Protein supply adequate")
        
        recommendations.append({
            "group": g,
            "recommendation": "\n".join(rec_text)
        })
    
    return jsonify({
        "total_me": safe_round(total_ME),
        "total_cp": safe_round(total_CP, 0),
        "evaluation": evaluated,
        "recommendations": recommendations
    })

if __name__ == '__main__':
    app.run(debug=True)