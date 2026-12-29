"""Read only verified slots. A missing case can never receive a score."""
"""Read-only reporting. Partial evidence is diagnostic and never becomes a complete family."""
from pathlib import Path
import sys,json,hashlib,math
HERE=Path(__file__).resolve().parent
MODES=('SLIMBUF','BITFORK')
CMP=(504,453.5,396,324.5,258,188.5,108)
READ=(552,497.5,440,364.5,298,232.5,143)
TARGET=(64,0,127,31,96,63,65,85,42,1,126,64)
EPS=.01*.78125  # mV. Descriptive only.

PINS={'SLIMBUF': {'0': '5267bbaa751a5fbdbe2fff8f586f02a73fd992c911441b9335615b10e3916f35', '1': 'a1106e30116fb2427104b49f96f618a9234c927f4397e63c0f7b010a3a508aaf', '2': '4f8f11f13c64e2cf98c4ce2f726c75bfc8fe4dee73c4bc13b2bbb886c21f38cf', '3': '1eb4f26cd6df1648832c20ff9c38b42376a5de39d737fc9f753a2f1594930b71', '4': '410bd1376fd912af643d9b1789d146a81bc0f16d22b831310bc35d363ef35779', '5': 'b87a74bf2a4926677a260135357115f4d830347628b3d29868ed411ba88c325e'}, 'BITFORK': {'0': '7f4c66e3c6ed34e0774e727ea6d49b8c0b2865fc95c13d625aa0acbcfa322e93', '1': '720d6073136e7c793231f765bd7c5a9254bbd2ccbf29eff9f26135d16adc3c91', '2': '2c669ecfb5e244098b0ec90365fc6084588a5e906cc19a514f066cb550557cd9', '3': '901b1a6c9f7eba9c394ea0d08ceda2336604b59c2ea770485c0a2b788bdaa92e', '4': 'ad9c9fc06c66627b5611826583662ed1072bcef55a433d2c98f0dea230b1b658', '5': '8dff2f7f276a955faa20823881a9a7f99bc0d0a85985e7ef88f3aef27003a59b'}}
BASE={'0/0': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.50274642444015, 'mX_mV': 176.02126160888005, 'pre_min': 899.8905638388892, 'yx': [0.08188683981347822, 0.10824319284483863, 0.44382414368726586, -894.7624008665094], 'sense': [-0.9614902018677185, -1.0719775825991746], 'decode': -886.7642016942084}, '0/1': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.08464939265798, 'mX_mV': 175.0092223027978, 'pre_min': 902.8277615929431, 'yx': [0.08048398116829958, 0.10849571021446991, 0.4250535669634701, -893.4129582145831], 'sense': [-0.5259488826731058, -0.6947242150394004], 'decode': -879.697200794164}, '0/2': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': 0, 'q': 0, 'mQ_mV': 112.26060134102602, 'mX_mV': 106.99972855595007, 'pre_min': 904.3153580714884, 'yx': [0.08002355227495173, 0.1085951352530401, 0.3168772698287512, -794.9466724045806], 'sense': [0.25689486433748243, 0.489858886615707], 'decode': -134.13046775448024}, '0/3': {'prefix': [0, 0, 1, 1, 1, 1], 'register': 31, 'internal': 1, 'q': 1, 'mQ_mV': 169.89449088958565, 'mX_mV': 166.142258561727, 'pre_min': 902.2522326817347, 'yx': [0.08089107521846017, 0.10831072232758743, 0.27493885753551695, 881.7152606172117], 'sense': [0.8551013094959217, 1.0014995183123574], 'decode': 745.147595911572}, '0/4': {'prefix': [1, 1, 0, 0, 0, 0], 'register': 96, 'internal': 0, 'q': 0, 'mQ_mV': 176.24109889016074, 'mX_mV': 175.41544977611522, 'pre_min': 901.1202274009852, 'yx': [0.08064180928704445, 0.1083515521498839, 0.43110130894683607, -893.953371102449], 'sense': [-0.6832610136651738, -0.8094368098336417], 'decode': -882.8037289414946}, '0/5': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.71583161247474, 'mX_mV': 176.42525003268378, 'pre_min': 903.9911745961087, 'yx': [0.08014720667324582, 0.10867212550442673, 0.4701396534059086, -895.3016878100849], 'sense': [-1.123928181783299, -1.209597463458067], 'decode': -889.1833844403835}, '0/6': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 175.76781106341025, 'mX_mV': 174.07305630772896, 'pre_min': 903.7348274212712, 'yx': [0.08010913101463757, 0.10843053938788216, 0.40473611882089244, -892.1714108122919], 'sense': [-0.3045638466113587, -0.49743008385405574], 'decode': -871.3950780045928}, '0/7': {'prefix': [1, 0, 1, 0, 1, 1], 'register': 86, 'internal': 0, 'q': 0, 'mQ_mV': 174.8330635119724, 'mX_mV': 172.49492083179464, 'pre_min': 899.8908407093176, 'yx': [0.08205126569714594, 0.1084051364498464, 0.38903274318658987, -890.0881992105691], 'sense': [-0.5779166257099178, -0.25038720545558135], 'decode': -853.754879381244}, '0/8': {'prefix': [0, 1, 0, 1, 0, 1], 'register': 42, 'internal': 0, 'q': 0, 'mQ_mV': 162.75339863712404, 'mX_mV': 157.60576065453532, 'pre_min': 902.8281428757314, 'yx': [0.08078111146539868, 0.10874096038878633, 0.3433775980500968, -870.2234170186599], 'sense': [-0.010439225678965158, 0.3032498631314411], 'decode': -575.7439242048745}, '0/9': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.02928499151233, 'mX_mV': 174.85571714098103, 'pre_min': 904.3154209918196, 'yx': [0.07989541806523448, 0.10855321189956157, 0.4217007577683489, -893.2090290914003], 'sense': [-0.4820152250368892, -0.6571202271030643], 'decode': -878.4403561239546}, '0/10': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': 0, 'q': 0, 'mQ_mV': 171.2132686687783, 'mX_mV': 167.7963227655747, 'pre_min': 902.2523035037119, 'yx': [0.08100519154572794, 0.1084702994859299, 0.3559073313082308, -883.9031733703807], 'sense': [-0.23626208350697198, 0.06342688048766831], 'decode': -777.6155504139659}, '0/11': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.02949639522217, 'mX_mV': 174.85841647657375, 'pre_min': 901.1202729293166, 'yx': [0.08062499226582531, 0.1083405578260681, 0.4193892188936843, -893.2124974303864], 'sense': [-0.49468761067964806, -0.658493066666324], 'decode': -878.4869471020223}, '1/0': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.36951791403794, 'mX_mV': 175.73157265268932, 'pre_min': 899.8905936761269, 'yx': [0.08187365356366172, 0.10822508386820573, 0.43524168207341063, -894.3756830563514], 'sense': [-0.8519064574991262, -0.9589888316015731], 'decode': -884.8930964598877}, '1/1': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.59361330694674, 'mX_mV': 176.19264214068153, 'pre_min': 902.8276705359823, 'yx': [0.08051867025881165, 0.10853989563372579, 0.4605233286259818, -894.9906981219609], 'sense': [-0.9592610449519725, -1.0966488074722065], 'decode': -887.8747577044851}, '1/2': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 127, 'internal': 1, 'q': 1, 'mQ_mV': 170.27614317641525, 'mX_mV': 166.61524079747858, 'pre_min': 904.315324222586, 'yx': [0.07997862268894096, 0.10852314310909605, 0.27043674790172645, 882.3425884770555], 'sense': [0.8173876109285629, 1.0159255103857276], 'decode': 754.5692194922372}, '1/3': {'prefix': [0, 0, 1, 1, 1, 1], 'register': 30, 'internal': None, 'q': None, 'mQ_mV': -154.99943500837617, 'mX_mV': -81.52844570310913, 'pre_min': 902.2522229641089, 'yx': [0.08092778670970802, 0.10837818659899767, 0.31435241795952606, -386.18677719503114], 'sense': [0.37839661054272256, 0.5528779957716097], 'decode': 9.523047944196376}, '1/4': {'prefix': [1, 1, 0, 0, 0, 0], 'register': 96, 'internal': 0, 'q': 0, 'mQ_mV': 175.46623329308366, 'mX_mV': 173.33666233688763, 'pre_min': 901.1204283497457, 'yx': [0.08056678090645164, 0.10826179702564787, 0.3928261584695747, -891.1981292445087], 'sense': [-0.2035366533270917, -0.38297945079386864], 'decode': -863.7275307129476}, '1/5': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 177.00243749544643, 'mX_mV': 176.9103905629182, 'pre_min': 903.9911443220628, 'yx': [0.0801577245365479, 0.10868931472907661, 0.49585261360630284, -895.9513901103953], 'sense': [-1.4333954946938547, -1.504645205064321], 'decode': -891.6300718464362}, '1/6': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 174.43880957080805, 'mX_mV': 171.9688557653347, 'pre_min': 903.7350621539084, 'yx': [0.08000854314457229, 0.10831987751760153, 0.38014061608464544, -889.3963255808374], 'sense': [0.007128894470270097, -0.2252338699242955], 'decode': -846.8091818527057}, '1/7': {'prefix': [1, 0, 1, 0, 1, 1], 'register': 86, 'internal': 0, 'q': 0, 'mQ_mV': 175.7809065769991, 'mX_mV': 174.11842756674636, 'pre_min': 899.8910205095099, 'yx': [0.08215865410363676, 0.10851096937801685, 0.40957149066434795, -892.2310610545195], 'sense': [-0.8407860307121382, -0.4769663377220468], 'decode': -871.8708506311631}, '1/8': {'prefix': [0, 1, 0, 1, 0, 1], 'register': 42, 'internal': 0, 'q': 0, 'mQ_mV': 130.8326817148213, 'mX_mV': 122.70895579451218, 'pre_min': 902.8279606092984, 'yx': [0.08072529078106072, 0.10866638060213063, 0.32822361446778814, -819.946997730138], 'sense': [0.18193815848781014, 0.47187604696148355], 'decode': -215.8622901643698}, '1/9': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.50571376196592, 'mX_mV': 176.01375692217727, 'pre_min': 904.3153099846006, 'yx': [0.0799513924432631, 0.10862491569594113, 0.45371641165843357, -894.7516547064209], 'sense': [-0.8720468482329125, -1.019489446470061], 'decode': -886.7974769511646}, '1/10': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 127, 'internal': 1, 'q': 1, 'mQ_mV': 62.28115979257893, 'mX_mV': 71.01920631201772, 'pre_min': 902.252215603167, 'yx': [0.08092139066786785, 0.10835854400693279, 0.3076590828669623, 730.1320395467703], 'sense': [0.3604674972182238, 0.6047396049190183], 'decode': 35.33115311664245}, '1/11': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.50859076356573, 'mX_mV': 176.02129029216954, 'pre_min': 901.1201776618457, 'yx': [0.0806632962378444, 0.10839363132322433, 0.4516220356347276, -894.7616432529144], 'sense': [-0.8941258684113791, -1.0219288226716117], 'decode': -886.8565621350039}, '3/0': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.5022509016759, 'mX_mV': 176.02014005167433, 'pre_min': 899.8905816579507, 'yx': [0.08188668171635527, 0.10824338127326882, 0.4437832857358899, -894.7609222572079], 'sense': [-0.9610089514104629, -1.0715394137104113], 'decode': -886.7578692714973}, '3/1': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.1621658321078, 'mX_mV': 175.21465928379007, 'pre_min': 902.8277590004975, 'yx': [0.08049286145967471, 0.10850740223690991, 0.4300613260603541, -893.6861816089913], 'sense': [-0.5884004546466031, -0.749437258750504], 'decode': -881.3009346513757}, '3/2': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': None, 'q': None, 'mQ_mV': -58.20227922390109, 'mX_mV': -5.514168377233233, 'pre_min': 904.3153679612813, 'yx': [0.08001886837905658, 0.10859008390241343, 0.3121630470727723, -559.7504665312304], 'sense': [0.3146836175936869, 0.5418552591860362], 'decode': 10.364527937255469}, '3/3': {'prefix': [0, 0, 1, 1, 1, 1], 'register': 31, 'internal': 1, 'q': 1, 'mQ_mV': 169.20969717829723, 'mX_mV': 165.29559951091315, 'pre_min': 902.2522092656681, 'yx': [0.08089015476070927, 0.10832277714962402, 0.2772978712597478, 880.5900845322639], 'sense': [0.8267170450714048, 0.9753565132845097], 'decode': 727.9152819679389}, '3/4': {'prefix': [1, 1, 0, 0, 0, 0], 'register': 96, 'internal': 0, 'q': 0, 'mQ_mV': 176.20359371729637, 'mX_mV': 175.32184478574663, 'pre_min': 901.1202491082889, 'yx': [0.08064217657260997, 0.10835187378711453, 0.428559698427307, -893.8287471215856], 'sense': [-0.6515934448345888, -0.7815562835326091], 'decode': -882.1190643829493}, '3/5': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.71575738623267, 'mX_mV': 176.4250370869877, 'pre_min': 903.9911889420948, 'yx': [0.08014942668307867, 0.10867572010374715, 0.4701353764128271, -895.301422237157], 'sense': [-1.1238615671228445, -1.2095349987769168], 'decode': -889.1826749576887}, '3/6': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 175.76551351871422, 'mX_mV': 174.0656740893904, 'pre_min': 903.7348451178119, 'yx': [0.08010926220867987, 0.1084307535870721, 0.40461471217497547, -892.1616681372061], 'sense': [-0.30305371602719333, -0.4961393182447864], 'decode': -871.3241532292218}, '3/7': {'prefix': [1, 0, 1, 0, 1, 1], 'register': 86, 'internal': 0, 'q': 0, 'mQ_mV': 174.6810094274094, 'mX_mV': 172.29283065323835, 'pre_min': 899.8908449523042, 'yx': [0.0820447702714091, 0.10840051615821267, 0.3870216839297882, -889.8221712205413], 'sense': [-0.5519355660875362, -0.22887969698433608], 'decode': -851.1688353271542}, '3/8': {'prefix': [0, 1, 0, 1, 0, 1], 'register': 42, 'internal': 0, 'q': 0, 'mQ_mV': 164.33520668965758, 'mX_mV': 159.45172822132636, 'pre_min': 902.8281785390722, 'yx': [0.08078827672943589, 0.10875119606691896, 0.34578922147898083, -872.7333759731997], 'sense': [-0.0409314418266149, 0.2778666070512372], 'decode': -609.5141969813669}, '3/9': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.108868281892, 'mX_mV': 175.0735810541357, 'pre_min': 904.3154162701218, 'yx': [0.07990534086923162, 0.1085651162807153, 0.42670211364657007, -893.4985601070692], 'sense': [-0.5444653707518228, -0.7116115920287029], 'decode': -880.201714808219}, '3/10': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': 0, 'q': 0, 'mQ_mV': 170.05630530316566, 'mX_mV': 166.3443942601912, 'pre_min': 902.2523062971583, 'yx': [0.08099197570231809, 0.10845833890527956, 0.3509118758991008, -881.9815938171454], 'sense': [-0.1731491981815907, 0.11771474227907675], 'decode': -749.168608531942}, '3/11': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.02727367978446, 'mX_mV': 174.8520960479054, 'pre_min': 901.1202875960709, 'yx': [0.08062694202442344, 0.10834330335205777, 0.41925376524727653, -893.2041268927276], 'sense': [-0.49296593308008596, -0.6570091435814902], 'decode': -878.4355178966543}, '4/0': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.76199744833184, 'mX_mV': 176.5214505200673, 'pre_min': 899.8905386521772, 'yx': [0.08190611193469977, 0.1082702331617611, 0.4653081799172014, -895.431066125282], 'sense': [-1.2558877347196358, -1.3193900364072988], 'decode': -889.638407738241}, '4/1': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 175.78637680350698, 'mX_mV': 174.13167138102156, 'pre_min': 902.8278497115504, 'yx': [0.08046204246750222, 0.1084687649473608, 0.40667668614594277, -892.2491705717046], 'sense': [-0.2815292246103809, -0.5070506304692799], 'decode': -871.9662565609764}, '4/2': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': 0, 'q': 0, 'mQ_mV': 138.84722025834833, 'mX_mV': 131.13861580840617, 'pre_min': 904.3153768428606, 'yx': [0.08002947462159682, 0.10860209968188883, 0.3217800859227964, -832.6766328191724], 'sense': [0.18494067169160644, 0.4478873466813411], 'decode': -273.9996157098258}, '4/3': {'prefix': [0, 0, 1, 1, 1, 1], 'register': 31, 'internal': 1, 'q': 1, 'mQ_mV': 170.24370807030107, 'mX_mV': 166.5771666881357, 'pre_min': 902.2522082589091, 'yx': [0.08089119325961747, 0.10832139670742436, 0.2725938160132273, 882.2919637875492], 'sense': [0.8927040591598825, 1.0163525143673269], 'decode': 753.869897459022}, '4/4': {'prefix': [1, 1, 0, 0, 0, 0], 'register': 96, 'internal': 0, 'q': 0, 'mQ_mV': 176.331379594508, 'mX_mV': 175.63199397612493, 'pre_min': 901.1202301537139, 'yx': [0.08064735638492948, 0.10835865806620859, 0.43844354819566433, -894.241880283937], 'sense': [-0.7837690358794589, -0.8788795881172291], 'decode': -884.3253322497799}, '4/5': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.65607364181687, 'mX_mV': 176.31314988719384, 'pre_min': 903.9911921672223, 'yx': [0.08014919408594778, 0.10867378550199192, 0.46410571187686855, -895.1518421540162], 'sense': [-1.04388499164736, -1.1526729786525038], 'decode': -888.564699931873}, '4/6': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 175.97792229278696, 'mX_mV': 174.71065879430645, 'pre_min': 903.7347848082667, 'yx': [0.08013454808826737, 0.10846202629909385, 0.4174562743163506, -893.0163107531807], 'sense': [-0.47134819212749335, -0.6252575188685796], 'decode': -877.2282177971756}, '4/7': {'prefix': [1, 0, 1, 0, 1, 1], 'register': 86, 'internal': 0, 'q': 0, 'mQ_mV': 173.86476986045207, 'mX_mV': 171.2150071530538, 'pre_min': 899.8907992602406, 'yx': [0.0820172835918811, 0.10837077739608958, 0.3769950226670744, -888.404533309429], 'sense': [-0.41863665481582757, -0.130030044604041], 'decode': -836.2054963165168}, '4/8': {'prefix': [0, 1, 0, 1, 0, 1], 'register': 42, 'internal': 0, 'q': 0, 'mQ_mV': 171.09496273497916, 'mX_mV': 167.64460201676425, 'pre_min': 902.8283232508849, 'yx': [0.08090150318264477, 0.10887891158779439, 0.3659647213853532, -883.7029006446179], 'sense': [-0.29191308460883647, 0.07259251415780454], 'decode': -774.7030468563589}, '4/9': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 175.6355241375678, 'mX_mV': 173.64445355768794, 'pre_min': 904.3155530482569, 'yx': [0.07984532941020461, 0.10849771978814715, 0.39922068986857084, -891.6049384412096], 'sense': [-0.18493307061658015, -0.4260896758338504], 'decode': -867.0360843988484}, '4/10': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': 0, 'q': 0, 'mQ_mV': 171.99035995567857, 'mX_mV': 168.78514923214982, 'pre_min': 902.2523345698611, 'yx': [0.08101083543613186, 0.10847894435414673, 0.3611165938061731, -885.2075602997764], 'sense': [-0.3136276679730372, 0.018885570967427157], 'decode': -795.9742895326846}, '4/11': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.0379944865325, 'mX_mV': 174.8816771660448, 'pre_min': 901.1202821843925, 'yx': [0.0806294844724107, 0.10834641143640056, 0.41898643957597415, -893.2435184159496], 'sense': [-0.48474858213728567, -0.6631388135435827], 'decode': -878.6833573228395}, '5/0': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.47231619509319, 'mX_mV': 175.95698149943806, 'pre_min': 899.8905807875816, 'yx': [0.08188633384145305, 0.1082412660908858, 0.44231456053523743, -894.6765985151263], 'sense': [-0.9474079716806045, -1.0459704701444252], 'decode': -886.3638631459679}, '5/1': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.30813175766116, 'mX_mV': 175.57567299754317, 'pre_min': 902.8277330082822, 'yx': [0.08050159435310889, 0.10852028397175673, 0.4396106844873202, -894.1670106439187], 'sense': [-0.7013422829380715, -0.859184522946407], 'decode': -883.930098562791}, '5/2': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 127, 'internal': 1, 'q': 1, 'mQ_mV': 150.11000291439285, 'mX_mV': 143.3355331358369, 'pre_min': 904.315355588505, 'yx': [0.08000387275319554, 0.10856488520369112, 0.29711130604584923, 850.3848825289422], 'sense': [0.4898813084913627, 0.7179795120930521], 'decode': 383.1564249226549}, '5/3': {'prefix': [0, 0, 1, 1, 1, 1], 'register': 31, 'internal': 1, 'q': 1, 'mQ_mV': 146.374135305668, 'mX_mV': 139.24914067567858, 'pre_min': 902.252222657836, 'yx': [0.08090769262378217, 0.10835332574833956, 0.3015337012610644, 844.5416495158458], 'sense': [0.5350728747661151, 0.701572891635351], 'decode': 342.42674083024497}, '5/4': {'prefix': [1, 1, 0, 0, 0, 0], 'register': 96, 'internal': 0, 'q': 0, 'mQ_mV': 176.04054741872199, 'mX_mV': 174.88922328406923, 'pre_min': 901.120277771105, 'yx': [0.08063025738499618, 0.10833525395560173, 0.41887226488051965, -893.2534379613874], 'sense': [-0.5367816183919558, -0.6668802082635921], 'decode': -878.7416043209782}, '5/5': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 177.01054379457037, 'mX_mV': 176.92316590472103, 'pre_min': 903.9911565318378, 'yx': [0.08015810883944141, 0.10869194423207773, 0.4974107635035807, -895.9684566986525], 'sense': [-1.456065871417536, -1.5142926391058609], 'decode': -891.6884602195503}, '5/6': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 175.60573577310697, 'mX_mV': 173.54689976699683, 'pre_min': 903.7348784680388, 'yx': [0.08008991220890493, 0.10840754799164642, 0.39758898748368665, -891.4759036124076], 'sense': [-0.21966161847228705, -0.41246312298255816], 'decode': -866.0094094736825}, '5/7': {'prefix': [1, 0, 1, 0, 1, 1], 'register': 86, 'internal': 0, 'q': 0, 'mQ_mV': 175.98229574578977, 'mX_mV': 174.72754589910602, 'pre_min': 899.8911254629817, 'yx': [0.0822093341037089, 0.10857733994225782, 0.4214080656601027, -893.038366733485], 'sense': [-0.9903072427536017, -0.6004927408276899], 'decode': -877.3997421476638}, '5/8': {'prefix': [0, 1, 0, 1, 0, 1], 'register': 43, 'internal': None, 'q': None, 'mQ_mV': -98.93693027163067, 'mX_mV': -34.38918812515507, 'pre_min': 902.827918181057, 'yx': [0.08069238484847574, 0.10862801360008234, 0.31709141803037255, 491.9273948304426], 'sense': [0.3299029167437766, 0.5824552653880346], 'decode': -11.253594987354928}, '5/9': {'prefix': [0, 0, 0, 0, 0, 0], 'register': 0, 'internal': 0, 'q': 0, 'mQ_mV': 176.00243339299607, 'mX_mV': 174.77983025863398, 'pre_min': 904.3154552405944, 'yx': [0.07988991454021743, 0.10854937025794698, 0.4191454692277148, -893.1082903426056], 'sense': [-0.43803090687788426, -0.6397907300880661], 'decode': -877.8082103653768}, '5/10': {'prefix': [1, 1, 1, 1, 1, 1], 'register': 126, 'internal': 0, 'q': 0, 'mQ_mV': 142.85577058895967, 'mX_mV': 135.42903319554785, 'pre_min': 902.2522543738793, 'yx': [0.08094436457565735, 0.10839449299601256, 0.3222301117215238, -838.9969899991434], 'sense': [0.18090439486468313, 0.43683989612054575], 'decode': -308.3984147895069}, '5/11': {'prefix': [1, 0, 0, 0, 0, 0], 'register': 64, 'internal': 0, 'q': 0, 'mQ_mV': 176.29342758081236, 'mX_mV': 175.54215254765077, 'pre_min': 901.1202404213304, 'yx': [0.08064396624854453, 0.10836674109430078, 0.43591402471463425, -894.1222036193018], 'sense': [-0.6963453616575634, -0.8476170373864989], 'decode': -883.7070890769384}}
sha=lambda b:hashlib.sha256(b).hexdigest()

def need(ok,message):
    if not ok: raise ValueError(message)

def margin(p, n):
    # mV. For internal evidence use (y,x), reversing the buffer inversion.
    m0, m1 = min(180-p, n-720), min(p-720, 180-n)
    return (0 if m0 >= 0 else 1 if m1 >= 0 else None), max(m0, m1)


def extract_point(w, bit, conv, ps):
    t = w['time_s']
    lo, hi = w['trace_bracket_s']
    need(abs(t - conv/1.75e9 - ps*1e-12) <= 1e-18 and lo <= t <= hi and
         hi-lo <= 1.01*2.5e-13, 'Decision time or bracket')
    fraction = 0.0 if lo == hi else (t-lo)/(hi-lo)

    def v(node):
        a, b = w['bracket_voltage_V'][node]
        x = w['voltage_V'][node]
        need(all(math.isfinite(z) for z in (a,b,x)) and (lo != hi or a == b)
             and abs(x-(a+fraction*(b-a))) < 1e-10, 'Decision endpoint')
        return x * 1e3

    z = dict(x=v(f'XCMP{bit}.x'), y=v(f'XCMP{bit}.y'), qp=v(f'q{bit}p'), qn=v(f'q{bit}n'),
             sense=v('sensep')-v('sensen'), bottom=v(f'b{bit}p')-v(f'b{bit}n'),
             main=v('mp')-v('mn'), low=v('lp')-v('ln'), clk=v(f'clk{bit}'),
             mid=v(f'qmid{bit}p')-v(f'qmid{bit}n'), decode=v(f'qdecode{bit}p')-v(f'qdecode{bit}n'))
    for k, value in [('x_minus_y_V',z['x']-z['y']), ('rawp_minus_rawn_V',z['qp']-z['qn']),
                     ('sensep_minus_sensen_V',z['sense']), ('bottomp_minus_bottomn_V',z['bottom']),
                     ('mp_minus_mn_V',z['main']), ('lp_minus_ln_V',z['low'])]:
        need(abs(w[k]*1e3-value) < 1e-7, 'Stored differential')
    return z




def observation(prefix,reg,bit,points):
    p=points['read']
    x,mx=margin(p['y'],p['x'])
    q,mq=margin(p['qp'],p['qn'])
    return dict(prefix=prefix,register=reg,bit=bit,q=q,internal=x,mX_mV=mx,mQ_mV=mq,
                read_diff_q_mV=p['qp']-p['qn'],absXY_mV=abs(p['x']-p['y']),samples_mV=points)

def collect(root,job):
    import study_run as core, bridge_direct as bridge
    need(root.resolve(strict=True)==root and job.isdecimal(),'Invalid location or ID')
    report=core.report(root)
    mode=core.design.MODES[0]
    need(report['accepted_arrays']=={'A':job} and report['diagnostic_only'] and
         report['stage_frontend_pass'] is report['full_112gs_adc_pass'] is None and
         not report['passing_hardware_groups'],'Receipt or status')
    cases={}
    for i,c in enumerate(report['cases']):
        if c['state']!='measured': continue
        need(c['array_id']==job and c['case_index']==i and c['design']==core.design.case_spec(i)
             and c['portable_sha256']==PINS[mode][str(i)],'Wrong trial')
        slots=[bridge.slot(c['rows'][j],c['raw_decisions'][j],c['codes'][j],j) for j in range(12)]
        result=dict(budget=bridge.budget(c,slots),sha256={k:c[k] for k in
                    ('phase_sha256','retirement_sha256','measurements_sha256','portable_sha256')}, slots=[])
        for j,s in enumerate(slots):
            bits=s['bits']
            checks=[]
            for h,b in enumerate(range(6,-1,-1)):
                w=c['rows'][j]['decision_witness']['b'+str(b)]
                pts={k:extract_point(w[k],b,j,ps) for k,ps in zip(('pre','compare','plus5','read'),
                     (CMP[b]-.5,CMP[b],CMP[b]+5,READ[b]),strict=True)}
                obs=observation(bits[:h],s['registered_565_code'],b,pts)
                need(obs['q']==bits[h],'Read polarity')
                if b in (4,3,0) or bits[h] is None: checks.append(obs)
            result['slots'].append(dict(conversion=j,target=TARGET[j],bits=bits,register=s['registered_565_code'],
                handoff_lsb=[s['values']['handoff'+p+'_lsb'] for p in ('55','65')],checks=checks))
        cases[str(i)]=result
    need(0<len(cases)==report['completed_cases']<=6,'No verified measurements')
    return dict(mode=mode,job=job,cases=cases,missing=[i for i in range(6) if str(i) not in cases],
                source={k:report[k] for k in ('submission_sha256','manifest_sha256','authorization_sha256','approval_sha256')},
                diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)

def registered(r):
    reg=r['register']
    return reg is not None and all(bit==((reg>>(6-h))&1) for h,bit in enumerate(r['prefix']+[r['q']]))


FOCI=('1/3','3/2','5/8')
def checks(slot,b):
    return next(x for x in slot['checks'] if x['bit']==b)

def summarize(r):
    pts=r['samples_mV']
    return {k:r[k] for k in ('prefix','register','internal','q','mQ_mV','mX_mV')} | dict(
      pre_min=min(pts['pre']['x'],pts['pre']['y']),yx=[pts[k]['y']-pts[k]['x'] for k in ('pre','compare','plus5','read')],
      sense=[pts[k]['sense'] for k in ('compare','plus5')],decode=pts['read']['decode'])

def valid(r):
    return (r['internal'] is not None and r['q']==r['internal'] and
            None not in r['prefix'] and registered(r))

def compare(a,b):
    if a is None or b is None:return dict(status='unavailable',comparable=False)
    sense=[y-x for x,y in zip(a['sense'],b['sense'],strict=True)]
    same=None not in a['prefix'] and a['prefix']==b['prefix'] and max(map(abs,sense))<=EPS
    delta=[y-x for x,y in zip(a['yx'],b['yx'],strict=True)]
    reset=min(a['pre_min'],b['pre_min'])>=720 and abs(delta[0])<=EPS
    info=dict(same_drive_and_prefix=same,reset_match=reset,comparable=same and reset,
        d_sense_mV=sense,d_yx_mV=delta,delta_abs_yx5_mV=abs(b['yx'][2])-abs(a['yx'][2]),
        dMX_mV=b['mX_mV']-a['mX_mV'],dMQ_mV=b['mQ_mV']-a['mQ_mV'],
        reference=a,trial=b,read_direction_kept=a['yx'][3]*b['yx'][3]>0,
        resolved_and_registered=valid(b),flip=a['q']!=None and b['q']!=None and a['q']!=b['q'],
        new_miss=a['q']!=None and b['q']==None)
    if not same:status='confounded'
    elif not reset:status='reset_changed'
    elif b['internal'] is None:status='internal_weak'
    elif b['q'] is None:status='output_missing'
    elif b['internal']!=b['q']:status='opposed'
    elif not registered(b):status='register_mismatch'
    elif info['flip']:status='flip'
    elif a['q'] is not None:status='preserved' if valid(a) else 'reference_inconsistent'
    elif not info['read_direction_kept']:status='changed_direction'
    else:status='restored'
    return dict(status=status,**info)

def judge(rows):
    selected=[rows.get(k,dict(status='unavailable',comparable=False)) for k in FOCI]
    if not all(r['comparable'] for r in selected):return 'inconclusive'
    if any(not r['read_direction_kept'] for r in selected):return 'direction_changed'
    if not all(r['resolved_and_registered'] for r in selected):return 'not_sufficient'
    return 'all_three_valid'

def fanout(rows):
    selected=[rows.get(k) for k in FOCI]
    if any(r is None or not r['comparable'] for r in selected):return 'inconclusive'
    subset=[r for r in selected if r['reference']['internal'] is not None and r['reference']['q'] is None]
    if not subset:return 'no_isolated_output_miss'
    if any(r['reference']['internal']!=r['trial']['internal'] for r in subset):return 'internal_changed'
    if any(r['trial']['q'] is None for r in subset):return 'not_sufficient'
    return 'all_eligible_restored' if all(r['status']=='restored' for r in subset) else 'direction_or_register_changed'

def observation_summary(a,b):
    result={}
    for trial in (a,b):
        rows={}
        for i,c in trial['cases'].items():
            for j,s in enumerate(c['slots']):
                key=i+'/'+str(j)
                rows[key]=compare(BASE.get(key),summarize(checks(s,0)))
        c=trial['cases'].get('5')
        check4=None
        if c:
            r=checks(c['slots'][8],4)
            check4=dict(valid_zero=valid(r) and r['q']==0 and r['prefix']==[0,1],observation=r)
        result[trial['mode']]=dict(versus_857603=rows,decision=judge(rows),b4_at_42=check4,
              missing=trial['missing'],budget={k:c['budget'] for k,c in trial['cases'].items()})
    matched={}
    for i in a['cases'].keys() & b['cases'].keys():
        for j in range(12):
            matched[i+'/'+str(j)]=compare(*[summarize(checks(t['cases'][i]['slots'][j],0)) for t in (a,b)])
    return dict(arms=result,matched_rows=matched,fanout_decision=fanout(matched),
         focal={k:matched.get(k,{'status':'unavailable'}) for k in FOCI},
         diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)

def joined(a,b):
    for trial,mode in zip((a,b),MODES,strict=True):
        need(trial['mode']==mode and trial['diagnostic_only'] is True and
             trial['stage_frontend_pass'] is trial['full_112gs_adc_pass'] is None and
             trial['job'].isdecimal() and trial['job'] not in ('857234','857240','857403','857409','857597','857603'),'Wrong arm')
        need(trial['cases'] and set(trial['cases'])=={str(i) for i in range(6) if i not in trial['missing']},'Inventory')
        need(trial['missing']==[i for i in range(6) if str(i) not in trial['cases']],'Invalid missing list')
        for i,c in trial['cases'].items():
            need(c['sha256']['portable_sha256']==PINS[mode][i] and len(c['slots'])==12,'Wrong input')
            for j,s in enumerate(c['slots']):
                need(s['conversion']==j and s['target']==TARGET[j] and len(s['bits'])==7,'Slot key')
                need([r['bit'] for r in s['checks']]==[6-h for h,x in enumerate(s['bits']) if x is None or 6-h in (4,3,0)],'Coverage')
                for r in s['checks']:
                    h=6-r['bit']
                    need(set(r['samples_mV'])=={'pre','compare','plus5','read'} and
                         all(set(p)=={'x','y','qp','qn','sense','bottom','main','low','clk','mid','decode'} and
                         all(type(v) in (int,float) and math.isfinite(v) for v in p.values()) for p in r['samples_mV'].values()),'Bad observation')
                    need(r==observation(s['bits'][:h],s['register'],r['bit'],r['samples_mV']) and r['q']==s['bits'][h],'Inconsistent bit')
    need(a['job']!=b['job'],'Repeated job')
    return observation_summary(a,b)

def load(path,h):
    p=Path(path)
    need(p.is_file() and not p.is_symlink(),'File required')
    data=p.read_bytes()
    need(sha(data)==h.lower(),'Fingerprint mismatch')
    return json.loads(data)

if __name__=='__main__':
    cmd,*args=sys.argv[1:]
    if cmd=='collect' and len(args)==2:
        result=collect(Path(args[0]),args[1])
    elif cmd=='join' and len(args)==4:
        result=joined(load(*args[:2]),load(*args[2:]))
        result['inputs_sha256']=args[1::2]
    else:
        sys.exit('collect ROOT ARRAY_ID | join FIRST_FILE FIRST_SHA SECOND_FILE SECOND_SHA')
    print(json.dumps(result,indent=1,sort_keys=True,allow_nan=False))

