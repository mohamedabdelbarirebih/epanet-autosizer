# EPANET Auto-Sizer: beginner’s guide

[Version française](GUIDE_UTILISATEUR.md)

EPANET Auto-Sizer chooses the pipe sizes for a water network you have drawn in EPANET 2.2. You give it the network and a few limits. It picks a diameter and a pressure class for every pipe, then gives you a new EPANET file.

## Words to know

| Word | What it means |
| --- | --- |
| Junction | A point where pipes meet or water is used |
| Demand | The water used at a junction, for example in litres per second (L/s) |
| DN | The nominal size of a pipe in mm. A bigger DN carries more water |
| PN | The pressure a pipe can withstand, in bar. A PN10 pipe is made for 10 bar |
| Pressure in metres (m) | How EPANET shows pressure. 10 m is about 1 bar |
| Velocity | How fast water moves in a pipe, in metres per second (m/s) |
| Rules | The limits your network must respect: a minimum pressure and a maximum velocity |

## Before you start

You need a Windows computer with EPANET 2.2 installed. To size your own network, draw it in EPANET first, and check that it has:

- a water source (a reservoir or a tank) with its water level
- the ground elevation of every junction
- the demand of every junction **at the busiest hour of the day**, or the daily average with an hourly pattern
- the real length of every pipe

You can type any diameter for now, such as 100 mm. The tool will replace it.

No network yet? You can still do the practice below.

## Install the tool

You do not need an administrator password.

1. Download `EPANET-AutoSizer-Setup.exe` from the [latest release](https://github.com/mohamedabdelbarirebih/epanet-autosizer/releases/latest), then double-click it.
2. Windows may show a blue “protected your PC” message, because the tool is new. If you trust the person who sent you the file, click **More info**, then **Run anyway**.
3. Choose English or French.
4. Keep **Start with Windows** ticked, so the button appears beside EPANET. Click **Next**, then **Install**.
5. Click **Finish**. The tool opens.

To update the tool, run the new setup file. You do not need to remove the old version first. To remove it, open Windows Settings, then Apps, and uninstall **EPANET Auto-Sizer**. Your networks are not touched.

## Practise first with the built-in example

This uses a small example network, so you cannot damage anything.

1. Open EPANET 2.2. A small **Auto-Size** button (French: **Dimensionner**) appears near the top right of its window.
2. Click it, or press **Ctrl+Shift+S**. The Auto-Sizer window opens. Choose **EN** or **FR** at the top right.
3. Click **Try with an example**.
4. Click **Next: the rules**, then **Size the pipes**.
5. Click the **Map** tab.

You should see **Every rule is respected**, a lowest pressure of 33.4 m, a highest velocity of 1.48 m/s and this map:

![Result window with the map of the example network: a thick pipe leaves the reservoir and thinner pipes reach the far junctions](images/map_en.png)

Thicker lines are bigger pipes. Point at a pipe or a junction to see its values.

## Size your own network

The tool has three steps, shown at the top of the window: Network, Rules and Result.

### Step 1: Network

**Save your project in EPANET first.** The tool reads the file on your disk, so it does not see changes you have not saved. Then click **Auto-Size** in EPANET. If the wrong network opens, click **Open another**.

The tool checks the network and lists what it finds. Points in red must be corrected in EPANET: save there, then click **Reload**. If nothing is red, click **Next: the rules**.

### Step 2: Rules

The numbers below match the red circles in the picture.

![Rules page with five numbered markers: 1 ready-made rules, 2 limits, 3 what the source can give, 4 fire check, 5 Size the pipes](images/rules_en.png)

1. **Choose Town, Village or Town + fire.** It fills in the limits for you. Use the table below.
2. **Check the limits.** Change a value only if your project or local rules ask for it.
3. **Read what your source can give.** If this line is red, no pipe size can reach your pressure. Raise the source in EPANET, or click the button that proposes a lower value.
4. **Check a fire** only if the network has fire hydrants. The tool proposes the hardest junctions; click the button beside **Hydrants** to choose yours.
5. **Click Size the pipes.** Most networks take a few seconds, very large ones a few minutes.

| Choice | Use it for | Max velocity | Min pressure | Smallest DN |
| --- | --- | --- | --- | --- |
| Town | Drinking water in a town. Start here if unsure | 1.5 m/s | 20 m | 63 mm |
| Village | Villages fed by gravity | 1.8 m/s | 10 m | 50 mm |
| Town + fire | Networks with fire hydrants | 2.0 m/s | 20 m, or 10 m during a fire | 90 mm |

### Step 3: Result

![Result page with four numbered markers: 1 verdict, 2 main figures, 3 tabs, 4 Save and open in EPANET](images/result_en.png)

1. **Verdict.** Green means every rule is respected. Red means at least one is not.
2. **Main figures,** each with your rule below it.
3. **Tabs.** Start with **To read**: it lists what to check. **Pipes** gives the new size of every pipe. DN160 PN6 means a 160 mm pipe made for 6 bar.
4. **Save and open in EPANET.** The result is saved beside your file with a name ending in `_sized`. Your original file is not changed.

In EPANET, run the analysis (Project, then Run Analysis) and look at the pressures and velocities yourself.

## When a rule cannot be respected

Some networks cannot reach the limits with any pipe. The tool then shows the nearest solution, the reason, and often a button to try again with a value that is possible. Do not build from a red result.

![Red result: 8 junctions stay below 60 m because the source is too low, with a button Try again with 41 m](images/red_result_en.png)

| What the tool says | What it means | What to do |
| --- | --- | --- |
| Junctions stay below the minimum | The source or the pump is too weak | Raise the source, add a pump or accept a lower pressure |
| Pipes are faster than the maximum | Even the largest pipe is not enough, or a pump, valve or tank sets the flow | Check the demands, pumps, valves and tanks |
| Pipes carry more pressure than their class allows | No pipe of that size is strong enough | Add a pressure-reducing valve, or use a catalogue with a higher PN |
| A tank runs empty | The tank is too small or fills too slowly | Give it more volume or more inflow |
| Junctions are not connected | Two pipes look joined on the map but are not | Connect them in EPANET |
| Negative pressure | The pipe passes over a point that is too high | Change the route or raise the source |
| Low velocity | Water may stay too long in a pipe | Advice only. Plan flushing points |

## If something goes wrong

- **No Auto-Size button:** click on the EPANET window. If it still does not appear, open the Start menu and click **EPANET Auto-Sizer - Button beside EPANET**.
- **The window opens without your network:** save the project in EPANET, then click **Open a network** and choose the file.
- **The file cannot be used:** read the message. It says which part of the file is wrong and what to do.

## Use your supplier’s pipes

The tool starts with a catalogue of 271 PE100 pipes. To use another one, open **More settings** on the Rules page, then choose **My catalogue (CSV)** in the **Catalogue** list. The CSV file needs the columns `dn_mm`, `pn` and `inner_diameter_mm`. To get a model to fill in, click **Open the Studio** on the Result page. In the Studio, open **2. Rules**, then **More settings**, and click **Download this catalogue (.csv)**.

## Final checks before you use the design

The tool helps you calculate. It does not replace an engineer’s review.

- [ ] The demands are for the busiest hour
- [ ] The result says **Every rule is respected**
- [ ] You have read every point in **To read**
- [ ] You have checked the valves and pumps yourself, because the tool does not size them
- [ ] A qualified engineer has reviewed the design before anything is bought or built

## Contact

EPANET Auto-Sizer is made by **Mohamed Abdelbari Rebih**.

- Email: [mohamedabdelbarirebih@gmail.com](mailto:mohamedabdelbarirebih@gmail.com)
- LinkedIn: [linkedin.com/in/mohamedabdelbarirebih](https://www.linkedin.com/in/mohamedabdelbarirebih)
