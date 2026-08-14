import os
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE

def create_presentation():
    prs = Presentation()
    # 16:9 Widescreen dimensions
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    # Color Palette
    BG_DARK = RGBColor(11, 15, 25)        # #0B0F19
    CARD_BG = RGBColor(17, 24, 39)        # #111827
    CARD_BORDER = RGBColor(30, 41, 59)    # #1E293B
    TEXT_WHITE = RGBColor(248, 250, 252)  # #F8FAFC
    TEXT_MUTED = RGBColor(148, 163, 184)  # #94A3B8
    CYAN_ACCENT = RGBColor(6, 182, 212)   # #06B6D4
    EMERALD_GREEN = RGBColor(16, 185, 129)# #10B981
    AMBER_WARN = RGBColor(245, 158, 11)   # #F59E0B
    PURPLE_ACCENT = RGBColor(139, 92, 246)# #8B5CF6

    def set_slide_bg(slide):
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
        bg.fill.solid()
        bg.fill.fore_color.rgb = BG_DARK
        bg.line.fill.background()
        return bg

    def add_header(slide, title_text, subtitle_text=None):
        tb = slide.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(11.7), Inches(1.2))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_top = tf.margin_right = tf.margin_bottom = 0
        
        p = tf.paragraphs[0]
        p.text = title_text
        p.font.size = Pt(28)
        p.font.bold = True
        p.font.color.rgb = TEXT_WHITE
        p.font.name = "Segoe UI"
        
        if subtitle_text:
            p2 = tf.add_paragraph()
            p2.text = subtitle_text
            p2.font.size = Pt(14)
            p2.font.color.rgb = CYAN_ACCENT
            p2.font.name = "Segoe UI"
            p2.space_before = Pt(4)

    def add_card(slide, left, top, width, height, title, body_bullets, title_color=CYAN_ACCENT):
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
        card.fill.solid()
        card.fill.fore_color.rgb = CARD_BG
        card.line.color.rgb = CARD_BORDER
        card.line.width = Pt(1.5)

        tb = slide.shapes.add_textbox(left + Inches(0.25), top + Inches(0.25), width - Inches(0.5), height - Inches(0.5))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_top = tf.margin_right = tf.margin_bottom = 0

        p = tf.paragraphs[0]
        p.text = title
        p.font.size = Pt(18)
        p.font.bold = True
        p.font.color.rgb = title_color
        p.font.name = "Segoe UI"
        p.space_after = Pt(10)

        for b in body_bullets:
            p_b = tf.add_paragraph()
            p_b.text = "• " + b
            p_b.font.size = Pt(13)
            p_b.font.color.rgb = TEXT_WHITE
            p_b.font.name = "Segoe UI"
            p_b.space_before = Pt(6)

    # -------------------------------------------------------------
    # SLIDE 1: Title Slide
    # -------------------------------------------------------------
    s1 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s1)

    tb = s1.shapes.add_textbox(Inches(1.0), Inches(2.0), Inches(11.3), Inches(3.5))
    tf = tb.text_frame
    tf.word_wrap = True

    p = tf.paragraphs[0]
    p.text = "ZELQORA"
    p.font.size = Pt(56)
    p.font.bold = True
    p.font.color.rgb = CYAN_ACCENT
    p.font.name = "Segoe UI"

    p2 = tf.add_paragraph()
    p2.text = "Kubernetes Fleet Intelligence & Autonomous SRE"
    p2.font.size = Pt(26)
    p2.font.bold = True
    p2.font.color.rgb = TEXT_WHITE
    p2.font.name = "Segoe UI"
    p2.space_before = Pt(12)

    p3 = tf.add_paragraph()
    p3.text = "Platforma inteligentă de monitorizare multi-cluster, diagnostic AI de la log la fix și remediere autonomă cu zero downtime."
    p3.font.size = Pt(16)
    p3.font.color.rgb = TEXT_MUTED
    p3.font.name = "Segoe UI"
    p3.space_before = Pt(16)

    # -------------------------------------------------------------
    # SLIDE 2: Problema din Industrie
    # -------------------------------------------------------------
    s2 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s2)
    add_header(s2, "Problema: De ce e dificil managementul Kubernetes la scară?", "COMPLEXITATEA OPERAȚIONALĂ DIN ECHIPELE DE DEVOPS ȘI SRE")

    add_card(s2, Inches(0.8), Inches(2.0), Inches(3.6), Inches(4.8), 
             "1. Haos Multi-Cloud", 
             [
                 "Echipele administrează clustere hibride pe Azure AKS, AWS EKS, GKE și Bare-Metal.",
                 "Comutarea între multiple console de cloud duce la vizibilitate fragmentată.",
                 "Lipsa unei viziuni unitare în timp real asupra stării întregii flote."
             ], AMBER_WARN)

    add_card(s2, Inches(4.8), Inches(2.0), Inches(3.6), Inches(4.8), 
             "2. MTTR Ridicat & Alert Fatigue", 
             [
                 "Când un pod pică (CrashLoopBackOff, OOMKilled), depanarea manuală durează 30-60 min.",
                 "Mii de alerte zgomotoase fără context și fără prioritate clară.",
                 "Inginerii SRE sunt blocați în investigații repetitive."
             ], AMBER_WARN)

    add_card(s2, Inches(8.8), Inches(2.0), Inches(3.6), Inches(4.8), 
             "3. Clustere Izolate (Private VNets)", 
             [
                 "Multe clustere enterprise sunt izolate în rețele private fără acces inbound.",
                 "Uneltele clasice cer VPN-uri complexe sau găuri de securitate în firewall.",
                 "Dificultate mare în colectarea centralizată a telemetriei."
             ], AMBER_WARN)

    # -------------------------------------------------------------
    # SLIDE 3: Soluția ZELQORA
    # -------------------------------------------------------------
    s3 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s3)
    add_header(s3, "Soluția ZELQORA: Observabilitate care trece la Acțiune", "TRANSFORMAREA MONITORIZĂRII PASIVE ÎN REMEDIERE ACTIVĂ")

    add_card(s3, Inches(0.8), Inches(2.0), Inches(5.6), Inches(4.8),
             "De la Date Brute la Diagnostic Instant",
             [
                 "Panou Unificat 'Traffic Light': Vezi într-o secundă starea globală a 50+ clustere.",
                 "AI Copilot Integrat: Citește automat log-urile de eroare și identifică cauza rădăcină (ex: Java Heap Space, ImagePullBackOff).",
                 "1-Liner Fix Generator: Furnizează direct comanda kubectl exactă pentru remediere.",
                 "Incident Blast Radius: Harta dependențelor arată impactul căderii asupra celorlalte microservicii."
             ], CYAN_ACCENT)

    add_card(s3, Inches(6.8), Inches(2.0), Inches(5.6), Inches(4.8),
             "Remediere Autonomă cu Siguranță Maximă",
             [
                 "Self-Healing cu 1-Click: Restarturi de deployment cu zero-downtime sau ajustare de memorie.",
                 "Blast Radius Guarantee: Asigură menținerea replicilor active; nu cauzează întreruperi de serviciu.",
                 "Avertizare & Diagnosticare Eșec: Dacă remedierea e blocată (RBAC / Cote depășite), sistemul explică de ce și oferă comanda manuală.",
                 "Arhitectură Duală: Conectare directă prin Kubeconfig sau agent Helm outbound securizat."
             ], EMERALD_GREEN)

    # -------------------------------------------------------------
    # SLIDE 4: Top Diferențiatori Tehnici
    # -------------------------------------------------------------
    s4 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s4)
    add_header(s4, "Top 4 Diferențiatori Tehnici ZELQORA", "ARHITECTURĂ CONSTRUITĂ PENTRU ENTERPRISE & VITEZĂ")

    add_card(s4, Inches(0.8), Inches(2.0), Inches(5.6), Inches(2.3),
             "🌌 3D Solar Orbit Visualizer",
             [
                 "Harta orbitală vizuală 3D a clusterelor grupate după starea de sănătate și numărul de pod-uri."
             ], CYAN_ACCENT)

    add_card(s4, Inches(6.8), Inches(2.0), Inches(5.6), Inches(2.3),
             "🤖 AI Root Cause Engine",
             [
                 "Algoritm care extrage cauzele din stivele de erori și sugerează patch-ul optim."
             ], PURPLE_ACCENT)

    add_card(s4, Inches(0.8), Inches(4.6), Inches(5.6), Inches(2.3),
             "🛡️ GitOps Drift Sentinel",
             [
                 "Detectează devierile dintre Git (ArgoCD/Flux) și starea live a clusterului, cu 1-click reconcile."
             ], EMERALD_GREEN)

    add_card(s4, Inches(6.8), Inches(4.6), Inches(5.6), Inches(2.3),
             "📊 FinOps & Executive SLA Reports",
             [
                 "Calcul automat de disponibilitate (99.98% SLA), MTTR și detectarea risipei de resurse (Cost Leak)."
             ], AMBER_WARN)

    # -------------------------------------------------------------
    # SLIDE 5: De ce o adoptă companiile? (Business ROI)
    # -------------------------------------------------------------
    s5 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s5)
    add_header(s5, "De ce adoptă companiile ZELQORA? (Business Value & ROI)", "BENEFICII FINANCIARE ȘI OPERAȚIONALE CU IMPACT DIRECT")

    add_card(s5, Inches(0.8), Inches(2.0), Inches(3.6), Inches(4.8),
             "📉 Reducere MTTR cu 80%",
             [
                 "Incidentele critice sunt diagnosticate în secunde prin AI.",
                 "Timpul de repunere în funcțiune scade de la ore la minute.",
                 "Protejează veniturile companiei și previne penalizările de SLA contractual."
             ], EMERALD_GREEN)

    add_card(s5, Inches(4.8), Inches(2.0), Inches(3.6), Inches(4.8),
             "💰 Economii FinOps Cloud",
             [
                 "Identifică containerele supradimensionate (CPU/RAM neutilizat).",
                 "Permite right-sizing instant pentru a reduce factura cloud cu 15-30%.",
                 "Raport de costuri exportabil direct pentru conducere."
             ], CYAN_ACCENT)

    add_card(s5, Inches(8.8), Inches(2.0), Inches(3.6), Inches(4.8),
             "⚡ Time-to-Value în 5 Min",
             [
                 "Zero modificări de cod sau refactorizare de infrastructură.",
                 "Instalare instantanee prin Helm chart sau import de Kubeconfig.",
                 "Interfață modernă, intuitivă, accesibilă oricărui inginer din echipă."
             ], PURPLE_ACCENT)

    # -------------------------------------------------------------
    # SLIDE 6: Integrare în Ecosistemul Existent
    # -------------------------------------------------------------
    s6 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s6)
    add_header(s6, "Integrare Nativă cu Uneltele Existente", "COMPATIBILITATE TOTALĂ CU PROMETHEUS, GRAFANA ȘI CHAT-OPS")

    add_card(s6, Inches(0.8), Inches(2.0), Inches(3.6), Inches(4.8),
             "Prometheus & Grafana",
             [
                 "Endpoint nativ /metrics expune indicatori de flotă către Prometheus.",
                 "Exportă scorul de sănătate ZELQORA pe dashboard-urile de companie din Grafana."
             ], CYAN_ACCENT)

    add_card(s6, Inches(4.8), Inches(2.0), Inches(3.6), Inches(4.8),
             "ChatOps Alerting",
             [
                 "Trimite alerte formatate instant pe Slack, Microsoft Teams, Discord și Webhooks.",
                 "Personalități configurabile (SRE Serios, DevOps Witty) cu suprimare de alerte zgomotoase."
             ], PURPLE_ACCENT)

    add_card(s6, Inches(8.8), Inches(2.0), Inches(3.6), Inches(4.8),
             "ArgoCD / Flux GitOps",
             [
                 "Sincronizare continuă cu repository-urile de GitOps.",
                 "Asigură conformitatea manifestelor declarate cu ce rulează efectiv în producție."
             ], EMERALD_GREEN)

    # -------------------------------------------------------------
    # SLIDE 7: Concluzie & Demo
    # -------------------------------------------------------------
    s7 = prs.slides.add_slide(blank_layout)
    set_slide_bg(s7)

    tb = s7.shapes.add_textbox(Inches(1.0), Inches(2.2), Inches(11.3), Inches(3.5))
    tf = tb.text_frame
    tf.word_wrap = True

    p = tf.paragraphs[0]
    p.text = "ZELQORA"
    p.font.size = Pt(44)
    p.font.bold = True
    p.font.color.rgb = CYAN_ACCENT
    p.font.name = "Segoe UI"

    p2 = tf.add_paragraph()
    p2.text = "„Prometheus și Grafana îți arată grafice.\nZELQORA îți spune exact ce s-a stricat, de ce, și îți repară problema cu un singur click.”"
    p2.font.size = Pt(22)
    p2.font.bold = True
    p2.font.color.rgb = TEXT_WHITE
    p2.font.name = "Segoe UI"
    p2.space_before = Pt(16)

    p3 = tf.add_paragraph()
    p3.text = "Live Demo & Dashboard: http://localhost:3000  •  Swagger API: http://localhost:8000/docs"
    p3.font.size = Pt(16)
    p3.font.color.rgb = EMERALD_GREEN
    p3.font.name = "Segoe UI"
    p3.space_before = Pt(24)

    output_path = os.path.join(os.getcwd(), "ZELQORA_Executive_Presentation.pptx")
    prs.save(output_path)
    print(f"Presentation generated successfully at: {output_path}")

if __name__ == "__main__":
    create_presentation()
